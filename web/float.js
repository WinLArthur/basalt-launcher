/* Basalt 启动器 · 最小化后的方形悬浮窗（轮换指标，操作在右键菜单） */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const PHASE_TEXT = {
    idle: "未运行", starting: "加载中", ready: "启动中", loaded: "运行中",
    stopping: "停止中", error: "出错", external: "运行中",
  };
  const METRICS = ["decode", "prefill", "spec"];
  const METRIC_LABELS = { decode: "解码速度", prefill: "预填充速度", spec: "投机解码" };
  const ROTATE_MS = 3600;
  const POLL_MS = 500;

  let metricIndex = 0;
  let pollBusy = false;
  let snapshot = {
    engine: {}, phase: "idle", error: "",
    values: { decode: 0, prefill: 0, spec: null },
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

  function readValues(engine, phase) {
    const active = phase === "loaded" || phase === "external";
    const last = ((engine.live || {}).last) || {};
    const decode = active ? decodeSpeed(engine) : 0;
    const prefill = active ? Math.max(0, Number(last.prompt_tps) || 0) : 0;
    const drafts = Number(last.drafts) || 0;
    const spec = (active && drafts > 0)
      ? Math.max(0, Math.min(100, (Number(last.drafts_ok) || 0) / drafts * 100))
      : null;
    return { decode, prefill, spec };
  }

  function pulse(el) {
    if (!el) return;
    el.classList.remove("is-switching");
    void el.offsetWidth;
    el.classList.add("is-switching");
  }

  function renderMetric(animate) {
    const key = METRICS[metricIndex];
    const card = $("float-card");
    if (card) card.dataset.metric = key;
    const caption = $("float-caption");
    if (caption) caption.textContent = tr(METRIC_LABELS[key]);

    const dotBox = $("float-dots");
    if (dotBox) {
      Array.from(dotBox.children).forEach((dot, i) => dot.classList.toggle("on", i === metricIndex));
    }

    const speed = $("float-speed");
    const unit = $("float-unit");
    const value = snapshot.values[key];
    let text = "—";
    let unitText = "tok/s";
    let tip = "";
    if (key === "spec") {
      unitText = "%";
      if (value !== null) {
        text = fmtNumber(value, 1);
        const last = (snapshot.engine.live || {}).last || {};
        tip = `${Number(last.drafts_ok) || 0}/${Number(last.drafts) || 0}`;
      } else {
        tip = snapshot.error || tr("等待请求");
      }
    } else if (value > 0) {
      text = value >= 1000 ? Math.round(value).toLocaleString("en-US") : fmtNumber(value, 1);
    } else {
      tip = snapshot.error || tr("等待请求");
    }
    if (speed) {
      speed.textContent = text;
      speed.title = tip;
    }
    if (unit) unit.textContent = unitText;
    if (animate) pulse($("float-body"));
  }

  function render(data) {
    const engine = (data && data.engine) || {};
    const phase = engine.phase || "idle";
    const active = phase === "loaded" || phase === "external";
    if (!active) metricIndex = 0;

    snapshot = { engine, phase, error: engine.error || "", values: readValues(engine, phase) };
    setPhase(phase);
    renderMetric(false);
  }

  async function poll() {
    if (pollBusy) return;
    pollBusy = true;
    try {
      const resp = await fetch("api/float", { cache: "no-store", credentials: "same-origin" });
      if (!resp.ok) throw new Error("float " + resp.status);
      render(await resp.json());
    } catch (e) {
      setPhase("error");
      const state = $("float-state");
      if (state) state.textContent = tr("连接中断");
      snapshot = { engine: {}, phase: "error", error: "", values: { decode: 0, prefill: 0, spec: null } };
      renderMetric(false);
    } finally {
      pollBusy = false;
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

  // 三项指标轮流展示，一次只看一项，数据每次轮询都即时刷新。
  setInterval(() => {
    if (document.hidden) return;
    if (!(snapshot.phase === "loaded" || snapshot.phase === "external")) return;
    metricIndex = (metricIndex + 1) % METRICS.length;
    renderMetric(true);
  }, ROTATE_MS);

  poll();
  setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
})();
