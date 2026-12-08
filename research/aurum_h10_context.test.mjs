import {deriveContext} from './aurum_h10_context.mjs';
const date=s=>Date.parse(s+'T00:00:00Z');
// Published Board H.10 archive rows, checked manually; no independent original revision timestamp proof.
const fixture=[
  {
    "series": "FED_H10_BROAD",
    "unit": "JAN06=100",
    "provenance": "dated_board_archive",
    "releaseDate": "2024-01-08",
    "url": "https://www.federalreserve.gov/releases/h10/20240108/",
    "values": [
      {
        "day": "2024-01-01",
        "value": null
      },
      {
        "day": "2024-01-02",
        "value": 119.6165
      },
      {
        "day": "2024-01-03",
        "value": 120.0407
      },
      {
        "day": "2024-01-04",
        "value": 119.9775
      },
      {
        "day": "2024-01-05",
        "value": 119.7474
      }
    ]
  },
  {
    "series": "FED_H10_BROAD",
    "unit": "JAN06=100",
    "provenance": "dated_board_archive",
    "releaseDate": "2024-01-16",
    "url": "https://www.federalreserve.gov/releases/h10/20240116/",
    "values": [
      {
        "day": "2024-01-08",
        "value": 119.6237
      },
      {
        "day": "2024-01-09",
        "value": 120.0296
      },
      {
        "day": "2024-01-10",
        "value": 120.1258
      },
      {
        "day": "2024-01-11",
        "value": 120.2516
      },
      {
        "day": "2024-01-12",
        "value": 119.9009
      }
    ]
  },
  {
    "series": "FED_H10_BROAD",
    "unit": "JAN06=100",
    "provenance": "dated_board_archive",
    "releaseDate": "2024-01-22",
    "url": "https://www.federalreserve.gov/releases/h10/20240122/",
    "values": [
      {
        "day": "2024-01-15",
        "value": null
      },
      {
        "day": "2024-01-16",
        "value": 120.9213
      },
      {
        "day": "2024-01-17",
        "value": 121.3823
      },
      {
        "day": "2024-01-18",
        "value": 121.2366
      },
      {
        "day": "2024-01-19",
        "value": 120.9947
      }
    ]
  }
];
function selfTest(){
 let n=0;const check=(x,m)=>{if(!x)throw Error(m);n++;};
 const expected=fixture.map(x=>x.releaseDate),d=(day)=>date(day)+12*3600000;
 const r=deriveContext(fixture,expected,d("2024-01-23"));
 check(r.status==="historical_macro_context_only"&&r.latestIndex===120.9947,"original source");
 check(r.priorReleaseIndex===119.9009&&Math.abs(r.weeklyChangeBps-91.225336286884)<.01,"weekly change");
 check(r.missingDailyValues===1,"holiday");
 check(!r.intradayFactor&&!r.observedAvailabilityVerified&&!r.archiveRevisionVerified&&!r.productionEligible&&r.action==="WAIT","modeled only");
 check(deriveContext(fixture,expected,d("2024-01-22")).latestIndex===119.9009,"same day not available");
 check(deriveContext(fixture,expected,d("2024-01-16")).status==="insufficient_prior_releases","holiday delay");
 check(deriveContext(fixture,expected,d("2024-01-17")).latestIndex===119.9009,"actual tuesday release date");
 check(deriveContext(fixture.slice(0,2),expected,d("2024-01-23")).status==="missing_expected_release","missing latest");
 check(deriveContext([fixture[0],fixture[2]],expected,d("2024-01-23")).status==="missing_expected_release","missing previous");
 check(deriveContext(fixture,expected,d("2024-02-03")).status==="stale_or_nonadjacent_week","expiry");
 check(deriveContext([fixture[0],fixture[0]],expected,d("2024-01-23")).status==="invalid_source_or_schedule","duplicates");
 check(deriveContext([...fixture].reverse(),expected,d("2024-01-23")).status==="invalid_source_or_schedule","order");
 check(deriveContext(fixture.map((r,i)=>i===2?{...r,url:"https://other.example"}:r),expected,d("2024-01-23")).status==="invalid_source_or_schedule","source binding");
 check(deriveContext(fixture.map((r,i)=>i===2?{...r,values:r.values.map((x,j)=>j===1?{...x,value:0}:x)}:r),expected,d("2024-01-23")).status==="invalid_source_or_schedule","bad value");
 check(deriveContext(fixture,["2024-01-08","2024-01-22"],d("2024-01-23")).status==="invalid_source_or_schedule","schedule gap");
 check(JSON.stringify(deriveContext(fixture,expected,d("2024-01-23")))===JSON.stringify(r),"deterministic");
 return n;
}
console.log('AURUM H10 context assertions passed: '+selfTest());
