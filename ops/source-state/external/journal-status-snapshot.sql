SELECT json_group_array(json_object('t',5,'n',NULL,'a',name,'b',key,'c',printf('%!.26g',at),'d',payload,'e',NULL)) AS journal_source_json
FROM (SELECT name,key,at,payload FROM bob_status_views_v1 ORDER BY name,key LIMIT 257);
