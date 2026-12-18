/* Basalt 启动器 · 最小化后的精简悬浮窗（操作全部在右键菜单） */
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

  function bridge() {
    return (window.pywebview && window.pywebview.api) || null;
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
    const phase = engine.phase || "idle";
    setPhase(phase);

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

  // 所有操作走右键菜单：展开主界面 / 透明度（30%–100%）/ 彻底退出。
  document.addEventListener("contextmenu", (ev) => {
    const api = bridge();
    if (!api || typeof api.show_float_menu !== "function") return;
    ev.preventDefault();
    api.show_float_menu(tr("展开主界面"), tr("透明度"), tr("彻底退出")).catch(() => {});
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) poll();
  });

  poll();
  setInterval(() => { if (!document.hidden) poll(); }, 1800);
})();
