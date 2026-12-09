"""Public text recognition stays exact and bounded on long near matches."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from xml.sax.saxutils import escape

import gold_research as gold
import youtube_feed_archive as archive
import youtube_research as youtube


VIDEO = 'abcdefghijk'
URL = 'https://www.youtube.com/watch?v=' + VIDEO
NOW = 1791334800


def video(title):
    return {'kind': 'YouTube', 'channelId': gold.MCO_CHANNEL,
            'title': title, 'url': URL, 'publishedAt': NOW}


def listing(title):
    row = {'richItemRenderer': {'content': {'lockupViewModel': {
        'contentId': VIDEO, 'contentType': 'LOCKUP_CONTENT_TYPE_VIDEO',
        'metadata': {'lockupMetadataViewModel': {'title': {'content': title}}}}}}}
    document = {
        'metadata': {'channelMetadataRenderer': {'externalId': gold.MCO_CHANNEL}},
        'contents': {'twoColumnBrowseResultsRenderer': {'tabs': [{'tabRenderer': {
            'selected': True, 'content': {'richGridRenderer': {'contents': [row]}}}}]}}}
    return ('var ytInitialData = ' + json.dumps(document) + ';').encode()


def feed(title):
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" '
            f'xmlns:yt="http://www.youtube.com/xml/schemas/2015">'
            f'<yt:channelId>{gold.MCO_CHANNEL}</yt:channelId><entry>'
            f'<yt:channelId>{gold.MCO_CHANNEL}</yt:channelId>'
            f'<title>{escape(title)}</title><published>2026-10-07T00:00:00Z</published>'
            f'<link href="{URL}"/></entry></feed>').encode()


def check_long_near_matches():
    """Run in a killable child: the old ambiguous whitespace takes minutes."""
    checks = unittest.TestCase()
    title = 'XAU' + ' ' * 190000 + 'EUR'
    with checks.assertRaises(ValueError):
        youtube.require_mco(video(title))
    checks.assertFalse(gold.allowed_item(video(title)))
    checks.assertEqual(archive.sanitize([video(title)]), [])
    checks.assertEqual(gold.classify('', title, 'Internet')['trend'], 'UNKLAR')
    checks.assertEqual(gold.channel_listing(listing(title), NOW), ([], 1))
    text = title + ' Neutral market context remains uncertain.' * 10
    result = youtube.assess([{'at': 23, 'text': text}], 'en')
    checks.assertFalse(result['mentions'])
    checks.assertEqual(result['goldMoments'], [])
    checks.assertEqual(result['outlook'], 'UNKLAR')
    checks.assertEqual(result['context'], '')
    def no_search(query):
        raise AssertionError('An unrecognized screenshot must not trigger search')
    with checks.assertRaises(ValueError):
        youtube.resolve_screenshot('XAU' + ' ' * 9500 + 'EUR', no_search)


class ResearchRegexBoundaries(unittest.TestCase):
    def test_aliases_preserve_channel_feed_archive_and_original_moments(self):
        aliases = ('XAUUSD', 'xau/usd', 'XAU \t/\n USD',
                   'xau\u00a0usd', 'XAU\u2003/\tUSD')
        for alias in aliases:
            with self.subTest(alias=repr(alias)):
                title = alias + ' market outlook for today'
                youtube.require_mco(video(title))
                self.assertTrue(gold.allowed_item(video(title)))
                saved = archive.sanitize([video(title)])
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0]['url'], URL)
                self.assertFalse(saved[0]['trustedTranscript'])
                self.assertEqual(saved[0]['outlook'], 'UNKLAR')
                self.assertEqual(len(gold.parse_feed(feed(title), gold.SOURCES[0], NOW)[0]), 1)
                self.assertEqual(len(gold.channel_listing(listing(title), NOW)[0]), 1)
                text = alias + ' rises today. ' + 'Market context remains uncertain. ' * 10
                result = youtube.assess([{'at': 123, 'text': text}], 'en')
                self.assertTrue(result['mentions'])
                self.assertEqual(result['goldMoments'], [123])
                self.assertEqual(result['trend'], 'LONG')
                self.assertEqual(result['outlook'], 'UNKLAR')

    def test_near_matches_do_not_admit_non_gold_videos(self):
        for alias in ('XAU', 'XAU/EUR', 'XAU//USD', 'XAU US D', 'XAU/US', 'golden'):
            with self.subTest(alias=alias):
                title = alias + ' market outlook for today'
                with self.assertRaises(ValueError):
                    youtube.require_mco(video(title))
                self.assertFalse(gold.allowed_item(video(title)))
                self.assertEqual(archive.sanitize([video(title)]), [])
                self.assertEqual(gold.parse_feed(feed(title), gold.SOURCES[0], NOW)[0], [])
                self.assertEqual(gold.channel_listing(listing(title), NOW)[0], [])
        wrong_channel = dict(video('XAU/USD outlook'), channelId='other')
        with self.assertRaises(ValueError):
            youtube.require_mco(wrong_channel)
        self.assertFalse(gold.allowed_item(wrong_channel))
        self.assertEqual(archive.sanitize([wrong_channel]), [])

    def test_screenshot_search_receives_only_the_identified_title(self):
        for alias in ('XAUUSD', 'XAU / USD', 'XAU\u00a0USD'):
            with self.subTest(alias=alias):
                title = alias + ' market outlook for today explained'
                queries = []
                def search(query):
                    queries.append(query)
                    return [{'url': URL, 'title': title, 'channel': 'MCO Markets'}]
                result = youtube.resolve_screenshot(title + '\nMCO Markets', search)
                self.assertEqual(result['url'], URL)
                self.assertEqual(queries, [title])

    def test_long_near_matches_finish_without_provider_calls(self):
        result = subprocess.run(
            [sys.executable, '-c',
             'from test_research_regex_boundaries import check_long_near_matches; '
             'check_long_near_matches()'],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
