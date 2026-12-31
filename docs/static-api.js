/* 静态看板接口适配层：读取每日生成的 JSON；写入走 Supabase 共享表，未配置时降级为浏览器本地 */
(function(){
  var PWD = "168861";
  var K = {
    notes: "xz_notes_v1", bundles: "xz_bundles_v1",
    dewu: "xz_dewu_v1", order: "xz_order_v1", seeded: "xz_seeded_v1"
  };
  var CFG = window.XIAOZHU_CONFIG || {};
  var SB = (CFG.supabaseUrl && CFG.supabaseKey) ? {
    url: String(CFG.supabaseUrl).replace(/\/+$/, "") + "/rest/v1/",
    headers: {
      "apikey": CFG.supabaseKey,
      "Authorization": "Bearer " + CFG.supabaseKey,
      "Content-Type": "application/json",
      "Prefer": "return=representation"
    }
  } : null;
  var base = null, basePromise = null;

  function read(name, def){
    try { var v = localStorage.getItem(name); return v === null ? def : JSON.parse(v); }
    catch(e){ return def; }
  }
  function write(name, val){
    try { localStorage.setItem(name, JSON.stringify(val)); }
    catch(e){ throw new Error("本地存储写入失败"); }
  }
  function fail(msg){ return Promise.reject(new Error(msg)); }
  function ok(obj){ return Promise.resolve(obj || {ok:true}); }
  function clone(o){ return JSON.parse(JSON.stringify(o)); }
  function nowTs(){ return new Date().toISOString().slice(0,19).replace("T"," "); }
  function sortNotes(arr){
    return arr.slice().sort(function(a,b){
      var da = String(a.deal_time || "").slice(0,10), db = String(b.deal_time || "").slice(0,10);
      if (da !== db) return da < db ? -1 : 1;
      return (Number(a.id) || 0) - (Number(b.id) || 0);
    });
  }

  function sb(method, table, query, body, extraHeaders){
    var h = Object.assign({}, SB.headers, extraHeaders || {});
    var opt = {method: method, headers: h};
    if (body !== undefined) opt.body = JSON.stringify(body);
    return fetch(SB.url + table + (query ? "?" + query : ""), opt).then(function(r){
      return r.text().then(function(t){
        var d = null;
        try { d = JSON.parse(t); } catch(e){}
        if (!r.ok) throw new Error((d && (d.message || d.error)) || ("共享服务请求失败 " + r.status));
        return d;
      });
    });
  }

  function loadShared(){
    return Promise.all([
      sb("GET", "board_notes", "select=*&order=deal_time.asc,id.asc"),
      sb("GET", "board_bundles", "select=*&order=id.asc"),
      sb("GET", "board_kv", "select=key,value")
    ]).then(function(res){
      var kv = {};
      (res[2] || []).forEach(function(x){ kv[x.key] = x.value; });
      return {notes: res[0] || [], bundles: res[1] || [], dewu: kv.dewu || {}, order: kv.order || []};
    });
  }
  function upsertKv(key, value){
    return sb("POST", "board_kv", "", [{key: key, value: value}],
      {"Prefer": "resolution=merge-duplicates,return=representation"});
  }

  function loadBase(){
    if (base) return Promise.resolve(base);
    if (!basePromise){
      basePromise = fetch("data/overview.json", {cache:"no-store"}).then(function(r){
        if (!r.ok) throw new Error("无法加载当日数据 (" + r.status + ")");
        return r.json();
      }).then(function(d){
        base = d;
        if (!SB && !read(K.seeded, false)){
          var seed = d.seed || {};
          write(K.notes, seed.notes || []);
          write(K.bundles, seed.bundles || []);
          write(K.dewu, seed.dewu_days || {});
          write(K.order, seed.order || []);
          write(K.seeded, true);
        }
        return d;
      });
    }
    return basePromise;
  }

  function mergeSkus(d, notes, dewu, order){
    var skus = clone(d.skus || []);
    var bySku = {};
    notes.forEach(function(n){ (bySku[n.sku_key] = bySku[n.sku_key] || []).push(n); });
    skus.forEach(function(s){
      s.notes = sortNotes(bySku[s.key] || []);
      s.dewu_days = dewu[s.key] !== undefined ? dewu[s.key] : s.dewu_days;
    });
    if (order && order.length){
      var rank = {};
      order.forEach(function(k,i){ rank[k] = i; });
      skus.sort(function(a,b){
        var ra = rank[a.key], rb = rank[b.key];
        if (ra === undefined) ra = 9999;
        if (rb === undefined) rb = 9999;
        return ra - rb || a.name.localeCompare(b.name, "zh-CN");
      });
    }
    return {date: d.date, skus: skus};
  }

  function getOverview(){
    return loadBase().then(function(d){
      if (SB) return loadShared().then(function(sh){ return mergeSkus(d, sh.notes, sh.dewu, sh.order); });
      return mergeSkus(d, read(K.notes, []), read(K.dewu, {}), read(K.order, []));
    });
  }

  function nextId(list){
    var m = 0;
    (list || []).forEach(function(x){ if (Number(x.id) > m) m = Number(x.id); });
    return m + 1;
  }

  function call(url, opt){
    opt = opt || {};
    var method = (opt.method || "GET").toUpperCase();
    var body = {};
    try { body = opt.body ? JSON.parse(opt.body) : {}; } catch(e){}
    var parts = url.split("?");
    var u = parts[0], q = {};
    if (parts[1]) parts[1].split("&").forEach(function(p){
      var kv = p.split("=");
      if (kv[0]) q[decodeURIComponent(kv[0])] = decodeURIComponent((kv[1] || "").replace(/\+/g, " "));
    });

    if (method === "GET" && u === "/api/overview") return getOverview();
    if (method === "GET" && u === "/api/history"){
      return fetch("data/history/" + encodeURIComponent(q.sku || "") + ".json", {cache:"no-store"})
        .then(function(r){ if (!r.ok) throw new Error("历史数据不存在"); return r.json(); });
    }
    if (method === "GET" && u === "/api/detail"){
      return fetch("data/detail/" + encodeURIComponent(q.sku || "") + ".json", {cache:"no-store"})
        .then(function(r){ if (!r.ok) throw new Error("档口明细不存在"); return r.json(); });
    }
    if (method === "GET" && u === "/api/bundles"){
      if (SB) return sb("GET", "board_bundles", "select=*&order=id.asc").then(function(d){ return {bundles: d || []}; });
      return ok({bundles: read(K.bundles, [])});
    }

    if (method === "POST" && u === "/api/notes"){
      var key = String(body.sku_key || "").trim();
      var dt = String(body.deal_time || "").trim();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(dt)) return fail("成交日期格式应为 YYYY-MM-DD");
      var qty = Number(body.qty), price = Number(body.price);
      if (!(qty > 0) || !(price > 0)) return fail("数量和单价必须大于 0");
      var note = {
        sku_key: key, deal_time: dt,
        buyer: String(body.buyer || "").trim().slice(0,60),
        qty: qty, price: price, created_at: nowTs()
      };
      if (SB){
        return sb("POST", "board_notes", "", [note]).then(function(rows){
          return {ok:true, note: (rows && rows[0]) || note};
        });
      }
      var notes = read(K.notes, []);
      note.id = nextId(notes);
      notes.push(note);
      write(K.notes, notes);
      return ok({ok:true, note:note});
    }

    var mDel = u.match(/^\/api\/notes\/(\d+)$/);
    if (method === "DELETE" && mDel){
      if (String(body.password || "") !== PWD) return fail("密码错误");
      var id = Number(mDel[1]);
      if (SB) return sb("DELETE", "board_notes", "id=eq." + encodeURIComponent(id)).then(function(){ return {ok:true}; });
      write(K.notes, read(K.notes, []).filter(function(n){ return Number(n.id) !== id; }));
      return ok({ok:true});
    }

    if (method === "POST" && u === "/api/dewu-days"){
      if (String(body.password || "") !== PWD) return fail("密码错误");
      var days = Math.round(Number(body.days) * 10) / 10;
      if (!(days >= 1 && days <= 3650)) return fail("天数须在 1–3650 之间");
      var dkey = String(body.sku_key || "");
      if (SB){
        return sb("GET", "board_kv", "key=eq.dewu&select=value").then(function(rows){
          var cur = (rows && rows[0] && rows[0].value) || {};
          cur[dkey] = days;
          return upsertKv("dewu", cur);
        }).then(function(){ return {ok:true, days:days}; });
      }
      var dewu = read(K.dewu, {});
      dewu[dkey] = days;
      write(K.dewu, dewu);
      return ok({ok:true, days:days});
    }

    if (method === "POST" && u === "/api/sku-order"){
      if (!Array.isArray(body.keys) || !body.keys.length) return fail("缺少 SKU 排序列表");
      if (SB) return upsertKv("order", body.keys).then(function(){ return {ok:true, keys:body.keys}; });
      write(K.order, body.keys);
      return ok({ok:true, keys:body.keys});
    }

    if (method === "POST" && u === "/api/bundles"){
      var items = (body.items || []).filter(function(x){ return Number(x.qty) > 0; });
      if (!items.length) return fail("请至少选择一个商品");
      var b = {
        name: String(body.name || "").trim() || "未命名套组",
        items: items, created_at: nowTs()
      };
      if (SB){
        return sb("POST", "board_bundles", "", [b]).then(function(rows){
          return {ok:true, bundle: (rows && rows[0]) || b};
        });
      }
      var bundles = read(K.bundles, []);
      b.id = nextId(bundles);
      bundles.push(b);
      write(K.bundles, bundles);
      return ok({ok:true, bundle:b});
    }

    var mBundle = u.match(/^\/api\/bundles\/(\d+)$/);
    if (method === "DELETE" && mBundle){
      var bid = Number(mBundle[1]);
      if (SB) return sb("DELETE", "board_bundles", "id=eq." + encodeURIComponent(bid)).then(function(){ return {ok:true}; });
      write(K.bundles, read(K.bundles, []).filter(function(x){ return Number(x.id) !== bid; }));
      return ok({ok:true});
    }

    return fail("未知接口：" + method + " " + u);
  }

  window.StaticAPI = {call: call, loadBase: loadBase, isShared: !!SB};
})();
