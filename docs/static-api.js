/* 静态看板接口：备忘/套组/得物/排序统一读取仓库导出的 JSON，由助手在对话中代维护 */
(function(){
  var MSG = "本看板备忘与设置由助手统一维护，请直接在对话中告知添加或修改。";
  var base = null, basePromise = null;
  function fail(msg){ return Promise.reject(new Error(msg)); }
  function ok(obj){ return Promise.resolve(obj || {ok:true}); }
  function clone(o){ return JSON.parse(JSON.stringify(o)); }
  function sortNotes(arr){
    return arr.slice().sort(function(a,b){
      var da = String(a.deal_time || "").slice(0,10), db = String(b.deal_time || "").slice(0,10);
      if (da !== db) return da < db ? -1 : 1;
      return (Number(a.id) || 0) - (Number(b.id) || 0);
    });
  }
  function loadBase(){
    if (base) return Promise.resolve(base);
    if (!basePromise){
      basePromise = fetch("data/overview.json", {cache:"no-store"}).then(function(r){
        if (!r.ok) throw new Error("无法加载当日数据 (" + r.status + ")");
        return r.json();
      }).then(function(d){ base = d; return d; });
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
      var seed = d.seed || {};
      return mergeSkus(d, seed.notes || [], seed.dewu_days || {}, seed.order || []);
    });
  }
  function call(url, opt){
    opt = opt || {};
    var method = (opt.method || "GET").toUpperCase();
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
      return loadBase().then(function(d){ return ok({bundles: (d.seed && d.seed.bundles) || []}); });
    }
    return fail(MSG);
  }
  window.StaticAPI = {call: call, loadBase: loadBase, isShared: true};
})();
