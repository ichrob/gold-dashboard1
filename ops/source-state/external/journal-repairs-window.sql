SELECT json_group_array(json_object('t',4,'n',n,'a',id,'b',kind,'c',code,'d',printf('%!.26g',at),'e',printf('%!.26g',received))) AS journal_source_json
FROM (SELECT rowid n,id,kind,code,at,received FROM bob_repairs_v1 WHERE rowid BETWEEN {first} AND {last} ORDER BY rowid);
