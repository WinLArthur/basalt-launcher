/* Basalt 启动器 · 最小化后的悬浮窗 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const PHASE_TEXT = {
    idle: "未运行", starting: "加载中", ready: "启动中", loaded: "运行中",
    stopping: "停止中", error: "出错", external: "运行中",
  };

  function tr(text) {
    try {
      return (window.I18N && window.I18N.t) ? window.I18N.t(text) : text;
    } catch (e) {
      return text;
    }
  }

  function trf(text, vars) {
    let out = tr(text);
    Object.keys(vars || {}).forEach((name) => {
      out = out.split("{" + name + "}").join(String(vars[name]));
    });
    return out;
  }

  function bridge() {
    return (window.pywebview && window.pywebview.api) || null;
  }

  async function expandMain() {
    const api = bridge();
    if (!api || typeof api.show_main !== "function") return;
    try { await api.show_main(); } catch (e) { /* 页面可能已经隐藏 */ }
  }

  async function exitLauncher() {
    const api = bridge();
    if (!api || typeof api.exit_launcher !== "function") return;
    try { await api.exit_launcher(); } catch (e) { /* 窗口已销毁 */ }
  }

  function fmtNumber(value, digits) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return n.toFixed(digits).replace(/\.0+$/, "");
  }

  function setPhase(phase) {
    const pill = $("float-pill");
    if (pill) pill.dataset.phase = phase;
    const state = $("float-state");
    if (state) state.textContent = tr(PHASE_TEXT[phase] || phase);
  }

  function decodeSpeed(engine) {
    let speed = Number(engine.live && engine.live.last && engine.live.last.decode_tps) || 0;
    const samples = engine.samples || [];
    if (samples.length) {
      const sample = samples[samples.length - 1];
      if (Date.now() / 1000 - Number(sample.t || 0) < 15) speed = Number(sample.v) || speed;
    }
    return speed;
  }

  function render(data) {
    const engine = (data && data.engine) || {};
    const settings = (data && data.settings) || {};
    const meta = (data && data.model_meta) || {};
    const phase = engine.phase || "idle";
    setPhase(phase);

    let model = engine.model || meta.name || "";
    if (!model && settings.last_model) {
      model = String(settings.last_model).split("\\").pop().replace(/\.basalt$/i, "");
    }
    $("float-model").textContent = model || tr("未选择模型");
    $("float-model").title = model || "";

    const speed = $("float-speed");
    if (phase === "loaded" || phase === "external") {
      const rate = decodeSpeed(engine);
      speed.textContent = rate > 0 ? `${fmtNumber(rate, 1)} tok/s` : tr("等待请求");
      speed.title = engine.error || "";
    } else if (phase === "starting" || phase === "ready") {
      speed.textContent = tr("正在加载模型…");
      speed.title = "";
    } else if (phase === "error") {
      speed.textContent = tr("启动失败");
      speed.title = engine.error || "";
    } else {
      speed.textContent = tr("等待启动");
      speed.title = "";
    }

    const bits = [];
    if (data && data.engine_version) bits.push(`Basalt ${data.engine_version}`);
    if ((phase === "loaded" || phase === "external") && engine.port) {
      bits.push(trf("端口 {p}", { p: engine.port }));
    }
    $("float-detail").textContent = bits.join(" · ");
  }

  async function poll() {
    try {
      const resp = await fetch("api/state", { cache: "no-store", credentials: "same-origin" });
      if (!resp.ok) throw new Error("state " + resp.status);
      render(await resp.json());
    } catch (e) {
      setPhase("error");
      const state = $("float-state");
      if (state) state.textContent = tr("连接中断");
      const speed = $("float-speed");
      if (speed) speed.textContent = "—";
    }
  }

  $("float-expand").addEventListener("click", expandMain);
  $("float-exit").addEventListener("click", exitLauncher);
  document.querySelectorAll(".pywebview-drag-region").forEach((el) => {
    el.addEventListener("dblclick", expandMain);
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") expandMain();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) poll();
  });

  poll();
  setInterval(() => { if (!document.hidden) poll(); }, 1800);
})();
