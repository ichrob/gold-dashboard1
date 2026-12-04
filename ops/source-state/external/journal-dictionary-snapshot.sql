SELECT json_group_array(json_object('t',2,'n',NULL,'a',code,'b',flags,'c',good,'d',bad,'e',NULL)) AS journal_source_json
FROM (SELECT code,flags,good,bad FROM bob_health_flags_v2 ORDER BY code,flags LIMIT 257);
