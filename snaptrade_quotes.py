"""Public issuer observations for existing holdings, including factor products.

This module cannot approve a product, estimate a quote, or access a broker.
SG chart points remain chart observations, never executable bid/ask evidence.
"""
import copy
from html.parser import HTMLParser
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import threading
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo
from snaptrade_portfolio import isin as valid_isin
from snaptrade_trades import decimal

BNP = 'https://derivate.bnpparibas.com/'
SG = 'https://www.sg-zertifikate.de/'
COMDIRECT = 'https://www.comdirect.de/'
MAX_AGE = 90
_IDENTITIES = {}
_LOCK = threading.Lock()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_json(url, headers=None):
    if not url.startswith((BNP, SG)):
        raise ValueError('Unexpected source')
    request = Request(url, headers={'Accept':'application/json', 'User-Agent':'Bob public holdings observation',
                                    'Cache-Control':'no-cache', **(headers or {})})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        body = response.read(500001)
    if len(body) > 500000:
        raise ValueError('Oversized source')
    return json.loads(body)


def stamp(value, bnp=False):
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        at = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if at.tzinfo is None:
            if not bnp:
                return None
            # BNP's bidDate/askDate use its German product-page local time.
            zone = ZoneInfo('Europe/Berlin')
            if at.replace(tzinfo=zone,fold=0).utcoffset()!=at.replace(tzinfo=zone,fold=1).utcoffset():
                return None
            at = at.replace(tzinfo=zone)
        return at.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def freshness(observation, now=None):
    q = copy.deepcopy(observation)
    now = now or datetime.now(timezone.utc)
    for side in ('bid', 'ask'):
        at = stamp(q.get(side+'At'))
        value = decimal(q.get(side))
        q[side+'Fresh'] = bool(at and value is not None and value > 0 and
                              0 <= (now-datetime.fromisoformat(at)).total_seconds() <= MAX_AGE)
    q['current'] = bool(q.get('identityVerified') and q.get('bidFresh') and q.get('askFresh')
                        and decimal(q['ask']) >= decimal(q['bid']) and not q.get('ended'))
    if q.get('ended'):
        q['code'] = 'ENDED'
    elif q.get('identityVerified'):
        q['code'] = 'CURRENT' if q['current'] else 'ONE_SIDED' if q['bidFresh'] or q['askFresh'] else 'STALE_OR_UNDATED'
    if q.get('code') == 'STALE_OR_UNDATED':
        if q.get('kind') == 'issuer-chart' and q.get('bid') is None and q.get('ask') is None:
            q['code'] = 'EMPTY_CHART'
        elif q.get('bid') and not q.get('ask'):
            q['code'] = 'STALE_BID_ONLY'
        elif q.get('ask') and not q.get('bid'):
            q['code'] = 'STALE_ASK_ONLY'
    single = q.get('secondarySingle')
    if single:
        side = 'bid' if single.get('bid') else 'ask'
        at = stamp(single.get(side+'At'))
        single['fresh'] = bool(at and single.get('currency') == q.get('currency')
            and 0 <= (now-datetime.fromisoformat(at)).total_seconds() <= MAX_AGE)
    q['tradeApproved'] = False
    q['isDegiroQuote'] = False
    return q


def valuation_comparison(position, observation, now=None):
    """Compare displayed values only; positions snapshot time is NOT a quote clock."""
    result = {'state': 'NO_CURRENT_MATCH', 'comparable': False,
              'brokerQuoteTimeVerified': False, 'readOnly': True}
    if (not isinstance(observation, dict) or position.get('csvLinkConflict')
            or not valid_isin(position.get('isin'))
            or observation.get('isin') != position.get('isin')
            or observation.get('currency') != position.get('currency')):
        return result
    q = freshness(observation, now)
    valuation = decimal(position.get('valuationPrice'))
    if not q['current'] or valuation is None or valuation <= 0:
        return result
    bid, ask = decimal(q['bid']), decimal(q['ask'])
    result['state'] = ('OUTSIDE_OBSERVED_SPREAD' if not bid <= valuation <= ask
                       else 'WITHIN_OBSERVED_SPREAD')
    # This is a displayed value difference, never a verified pricing error.
    result['differenceToBidPct'] = str((valuation-bid)/bid*100)
    return result


def parse_bnp(data, isin, currency, now=None):
    now = now or datetime.now(timezone.utc)
    r = data['result']
    config = r['config']
    if (r.get('isin') != isin or r.get('currency', {}).get('isoCode') != currency
            or not str(r.get('issuerCompanyName', '')).startswith('BNP Paribas')):
        raise ValueError('Issuer identity mismatch')
    if any(type(config.get(k)) is not bool for k in ('isKnockedOut', 'isMaturedOrKnockOut', 'isCanceled', 'isLifeCycleEnded')):
        raise ValueError('Issuer status unknown')
    bid, ask = decimal(r.get('bid')), decimal(r.get('ask'))
    q = dict(isin=isin, currency=currency, identityVerified=True, kind='issuer-bid-ask',
             source='BNP Paribas · Depotbeobachtung', sourceUrl=BNP+'product-details/'+isin+'/',
             observedAt=now.isoformat(), bid=str(bid) if bid is not None and bid>0 else None,
             ask=str(ask) if ask is not None and ask>0 else None,
             bidAt=stamp(r.get('bidDate'), True), askAt=stamp(r.get('askDate'), True),
             ended=any(config[k] for k in ('isKnockedOut','isMaturedOrKnockOut','isCanceled','isLifeCycleEnded')))
    return freshness(q, now)


def parse_sg(product, points, isin, currency, now=None):
    now = now or datetime.now(timezone.utc)
    if (product.get('Isin') != isin or type(product.get('Id')) is not int or product['Id']<=0
            or product.get('Currency') != currency or product.get('ExchangeCode') != 'CBDE'
            or type(product.get('Status')) is not int):
        raise ValueError('Issuer identity mismatch')
    status = product['Status']
    q = dict(isin=isin, currency=currency, identityVerified=True, kind='issuer-chart',
             source='Société Générale · datierter Chartpunkt', sourceUrl=SG+'product-details/'+isin.lower(),
             observedAt=now.isoformat(), bid=None, ask=None, bidAt=None, askAt=None,
             ended=bool(status & (2|8|16|32)) or not status & 1 or
                   (product.get('ProductClassificationId') != 44100 and bool(product.get('TodayBarrierHitDate'))))
    if not isinstance(points, list) or len(points)>10000:
        raise ValueError('Invalid chart data')
    previous = None
    for point in points:
        at = stamp(point.get('Date'))
        bid, ask = decimal(point.get('Bid')), decimal(point.get('Ask'))
        # SG explicitly uses zero ask for an unavailable brief side.
        if (not at or bid is None or ask is None or bid<=0 or ask<0
                or (ask>0 and ask<bid) or (previous and at<previous)):
            raise ValueError('Invalid chart point')
        previous = at
    if points:
        # This is the point's original shared timestamp, not a request clock.
        q.update(bid=str(bid), ask=str(ask) if ask>0 else None,
                 bidAt=at, askAt=at if ask>0 else None)
    return freshness(q, now)


class _CellLabels(HTMLParser):
    """Parse one quote row without trusting attribute spelling or order."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = {}
        self._label = None
        self._chunks = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() not in ('td', 'th'):
            return
        labels = [value for key, value in attrs if key.lower() == 'data-label']
        if len(labels) > 1:
            raise ValueError('Ambiguous quote row')
        if labels:
            label = labels[0]
            if label in self.cells:
                raise ValueError('Ambiguous quote row')
            self._label = label
            self._chunks = []

    def handle_data(self, data):
        if self._label is not None:
            self._chunks.append(data)

    def handle_endtag(self, tag):
        if tag.lower() in ('td', 'th') and self._label is not None:
            self.cells[self._label] = ''.join(self._chunks)
            self._label = None
            self._chunks = []


def _same_venue_eur(text, venue):
    # Only the selected issuer venue is relevant. A Stuttgart/Frankfurt
    # price, the underlying or a portfolio currency cannot prove this.
    if text.count('Kursdaten ') != 1:
        return False
    block = text.partition('Kursdaten ')[2].partition('Stammdaten ')[0]
    if block.count('Börse ') != 1 or not block.startswith('Börse '+venue+' Geld '):
        return False
    return re.findall(r'\bAktuell\s+(?:[A-Z]\s+)?[0-9.,]+\s*([A-Z]{3})\b',block)==['EUR']


def parse_comdirect(html, isin, currency, issuer, now=None, primary=None):
    """Separate holdings reader: never loosen the gold KO product parser."""
    from public_product_terms import plain
    now = now or datetime.now(timezone.utc)
    text = plain(html)
    if currency != 'EUR' or not valid_isin(isin) or not isin.startswith('DE000'):
        raise ValueError('Secondary identity mismatch')
    wkn = isin[5:11]
    header = re.findall(r'\bWKN:\s*([A-Z0-9]{6})\s+ISIN:\s*([A-Z0-9]{12})\b',text)
    if set(header) != {(wkn,isin)}:
        raise ValueError('Secondary header mismatch')
    section = text.partition('Stammdaten ')[2].split('Kennzahlen ',1)[0].split(' Basiswert ',1)[0]
    if set(re.findall(r'\bISIN\s+([A-Z0-9]{12})\s+WKN\s+([A-Z0-9]{6})\b',section)) != {(isin,wkn)}:
        raise ValueError('Secondary terms mismatch')
    labels = re.findall(r'\bEmittent\s+(.{1,70}?)\s+Währung\s+([A-Z]{3}|--)(?=\s|$)',section)
    if len(labels)!=1 or labels[0][0]!=issuer:
        raise ValueError('Secondary issuer mismatch')
    venue = {'Société Générale':'LT Societe Generale','BNP Paribas':'LT BNP Paribas'}[issuer]
    # A USD underlying or a price at another venue cannot establish the
    # currency of this LT row. Require explicit row evidence on mismatch.
    direct = (primary or {})
    exact = (direct.get('identityVerified') is True and direct.get('isin')==isin
             and direct.get('currency')==currency and direct.get('ended') is False
             and direct.get('kind')==('issuer-chart' if issuer=='Société Générale' else 'issuer-bid-ask'))
    found = []
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',html,re.S|re.I):
        parser = _CellLabels()
        parser.feed(row)
        parser.close()
        cells = {label: plain(value) for label, value in parser.cells.items()}
        if cells.get('LiveTrading')!=venue:
            continue
        prices=[]
        currencies=[]
        for side in ('Geld','Brief'):
            raw=cells.get(side,'')
            if raw in ('Realtime Kurs--','Realtime Kurs --','--'):
                prices.append(None)
                continue
            match=re.fullmatch(r'Realtime Kurs\s*((?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,6})(?:\s*([A-Z]{3}))?',raw)
            if not match:
                raise ValueError('Missing quote side')
            prices.append(Decimal(match[1].replace('.','').replace(',','.')))
            currencies.append(match[2])
        if not currencies:
            raise ValueError('Missing quote side')
        row_currency=cells.get('Währung')
        if (row_currency not in (None,currency) or any(c not in (None,currency) for c in currencies)
                or labels[0][1]!=currency and not (exact and (row_currency==currency or all(c==currency for c in currencies)
                    or _same_venue_eur(text,venue)))):
            if row_currency is None and not any(currencies) and prices.count(None)==1:
                raise ValueError('Secondary currency and side missing')
            raise ValueError('Secondary currency mismatch')
        day, clock = cells.get('Datum',''), cells.get('Zeit','')
        if not re.fullmatch(r'\d{2}\.\d{2}\.(?:\d{2}|\d{4})',day) or not re.fullmatch(r'\d{2}:\d{2}(?::\d{2})?',clock):
            raise ValueError('Missing or ambiguous quote time')
        fmt = ('%d.%m.%Y' if len(day)==10 else '%d.%m.%y') + (' %H:%M:%S' if len(clock)==8 else ' %H:%M')
        at=datetime.strptime(day+' '+clock,fmt)
        zone=ZoneInfo('Europe/Berlin')
        if at.replace(tzinfo=zone,fold=0).utcoffset()!=at.replace(tzinfo=zone,fold=1).utcoffset() or any(x is not None and x<=0 for x in prices) or (all(prices) and prices[0]>prices[1]):
            raise ValueError('Ambiguous time or quote')
        found.append(dict(isin=isin,currency=currency,identityVerified=True,kind='secondary-issuer-row',
            source='comdirect · '+venue,sourceUrl=COMDIRECT+'inf/zertifikate/'+isin,
            observedAt=now.isoformat(),bid=str(prices[0]) if prices[0] else None,ask=str(prices[1]) if prices[1] else None,
            bidAt=at.replace(tzinfo=zone).isoformat() if prices[0] else None,
            askAt=at.replace(tzinfo=zone).isoformat() if prices[1] else None,ended=False))
    if len(found)!=1:
        raise ValueError('Duplicate issuer rows' if found else 'Missing or ambiguous issuer row')
    return freshness(found[0],now)


def _retain_pair(position, primary, now=None):
    """Keep only a still valid pair from the same listing on a dated regression."""
    old = position.get('issuerObservation')
    if (not isinstance(old,dict) or position.get('csvLinkConflict')
            or primary.get('code') != 'STALE_OR_UNDATED' or primary.get('ended')
            or not primary.get('identityVerified') or not old.get('identityVerified')
            or any(primary.get(k) != old.get(k) for k in ('isin','currency','source','kind'))
            or any(not position.get(k) or primary.get(k)!=position[k] for k in ('isin','currency'))):
        return primary
    old = freshness(old,now)
    if not old['current']:
        return primary
    for side in ('bid','ask'):
        t = stamp(primary.get(side+'At'))
        if not t or datetime.fromisoformat(t) >= datetime.fromisoformat(stamp(old[side+'At'])):
            return primary
    if not (decimal(primary.get('bid')) and decimal(primary.get('ask'))
            and 0 < decimal(primary['bid']) <= decimal(primary['ask'])):
        return primary
    old['lastAttemptAt'] = primary.get('observedAt')
    old['lastAttemptState'] = 'OLDER_SOURCE_PAIR'
    return old


def secondary(position, primary):
    if primary.get('current') or primary.get('ended') or position.get('currency')!='EUR':
        return primary
    from public_product_terms import open_public_page
    name=(position.get('name') or '').upper()
    issuer='BNP Paribas' if name.startswith('BNP ') else 'Société Générale' if name.startswith(('SG ','SOCIÉTÉ GÉNÉRALE','SOCIETE GENERALE')) else None
    if not issuer:
        return primary
    try:
        request=Request(COMDIRECT+'inf/zertifikate/'+position['isin'],headers={'User-Agent':'Bob public holdings observation','Accept':'text/html','Cache-Control':'no-cache','Pragma':'no-cache'})
        with open_public_page(request,timeout=5) as response:
            if not response.url.startswith(COMDIRECT):
                raise ValueError('Unexpected secondary redirect')
            body=response.read(2000001)
        if len(body)>2000000:
            raise ValueError('Oversized secondary response')
        value=parse_comdirect(body.decode('utf-8'),position['isin'],position['currency'],issuer,primary=primary)
        if value['current']:
            return value
        primary['secondaryState'] = value['code']
        if value['code']=='ONE_SIDED':
            primary['secondarySingle'] = {k:value[k] for k in ('bid','ask','bidAt','askAt','source','currency')}
    except (ValueError, KeyError) as exc:
        primary['secondaryState'] = {
            'Secondary identity mismatch':'IDENTITY_MISMATCH',
            'Secondary header mismatch':'HEADER_MISMATCH',
            'Secondary terms mismatch':'TERMS_MISMATCH',
            'Secondary issuer mismatch':'ISSUER_MISMATCH',
            'Secondary currency mismatch':'CURRENCY_MISMATCH',
            'Secondary currency and side missing':'CURRENCY_AND_SIDE_MISSING',
            'Duplicate issuer rows':'DUPLICATE_ROW',
            'Missing quote side':'MISSING_SIDE',
            'Missing or ambiguous issuer row':'NO_UNIQUE_ROW',
            'Missing or ambiguous quote time':'NO_QUOTE_TIME',
        }.get(str(exc),'UNAVAILABLE_OR_INVALID')
    except Exception:
        primary['secondaryState'] = 'UNAVAILABLE_OR_INVALID'
    return _retain_pair(position,primary)


def get_observation(position, get=read_json):
    isin, currency = position.get('isin'), position.get('currency')
    q = dict(isin=isin, currency=currency, code='UNSUPPORTED', identityVerified=False,
             current=False, observedAt=datetime.now(timezone.utc).isoformat())
    if not valid_isin(isin) or not re.fullmatch('[A-Z]{3}', currency or ''):
        return q
    name = (position.get('name') or '').upper()
    try:
        # Names select a reader only. The issuer response must prove the ISIN.
        if name.startswith('BNP '):
            data = get(BNP+'apiv2/api/v1/product/header/'+isin+'?_='+str(int(time.time()//30)*30000),
                       {'clientid':'0', 'languageid':'de'})
            return secondary(position,parse_bnp(data, isin, currency))
        if name.startswith(('SG ', 'SOCIÉTÉ GÉNÉRALE', 'SOCIETE GENERALE')) and currency=='EUR':
            with _LOCK:
                cached = _IDENTITIES.get((isin,currency))
            cache_valid = cached and time.monotonic()-cached[0]<300
            product = cached[1] if cache_valid else get(SG+'EmcWebApi/api/Products/'+isin)
            # Validate before constructing the quote URL from the issuer's ID.
            parse_sg(product, [], isin, currency)
            if not cache_valid:
                with _LOCK:
                    if len(_IDENTITIES)>=256:
                        _IDENTITIES.pop(next(iter(_IDENTITIES)))
                    _IDENTITIES[(isin,currency)] = (time.monotonic(), product)
            # Revalidate the chart once per existing observation slot. Only the
            # issuer's Date field can establish freshness.
            previous = position.get('issuerObservation') or {}
            # Switch request form in the next normal slot only. No retries,
            # no transfer of prices between responses or instruments.
            same = (previous.get('isin') == isin and previous.get('currency') == currency
                    and previous.get('kind') == 'issuer-chart')
            canonical = same and (previous.get('code') == 'EMPTY_CHART'
                                  or previous.get('canonicalChart') is True and previous.get('current') is True)
            if same and previous.get('canonicalChart') and previous.get('code') == 'EMPTY_CHART':
                canonical = False
            url = SG+'EmcWebApi/api/Prices/Live?productId='+str(product['Id'])
            if not canonical:
                url += '&_='+str(int(time.time()//30)*30000)
            result = parse_sg(product, get(url), isin, currency)
            result['canonicalChart'] = canonical
            return secondary(position,result)
    except Exception:
        q['code'] = 'SOURCE_UNAVAILABLE'
    return secondary(position,q)


def terminal_observation(product, get=None, now=None):
    """Read only an exact issuer's original lifecycle record, without chart I/O.

    Called by the existing active-trade worker only when the normal quote
    cannot establish a reliable lifecycle. No orders or implied settlement.
    """
    get=get or read_json
    now=now or datetime.now(timezone.utc)
    isin,currency=product.get('isin'),product.get('currency')
    source=str(product.get('source') or '')
    if not valid_isin(isin) or currency not in ('EUR','CHF'):return None
    try:
        if source.startswith('Société Générale ·') and currency=='EUR':
            raw=get(SG+'EmcWebApi/api/Products/'+isin)
            observation=parse_sg(raw,[],isin,currency,now)
            status=raw['Status']
            # Generic inactive or missing active bit is not terminal proof.
            if not status & (2|8|16|32):return None
            proof={'issuerRawStatus':status}
        elif source.startswith('BNP Paribas ·'):
            raw=get(BNP+'apiv2/api/v1/product/header/'+isin+'?_='+str(int(time.time()//30)*30000),
                    {'clientid':'0','languageid':'de'})
            observation=parse_bnp(raw,isin,currency,now)
            flags=raw['result']['config']
            # Require an explicit KO or lifecycle-ended flag, not a suspension.
            if not (flags['isKnockedOut'] or flags['isLifeCycleEnded']):return None
            proof={'issuerKnockedOut':flags['isKnockedOut'],'issuerLifeCycleEnded':flags['isLifeCycleEnded']}
        else:return None
        if observation.get('identityVerified') is not True or observation.get('ended') is not True:return None
        return dict(isin=isin,currency=currency,source=observation['source'],
                    observedAt=observation['observedAt'],kind='issuer-terminal',
                    settlementConfirmed=False,brokerOrder=False,**proof)
    except Exception:
        return None
