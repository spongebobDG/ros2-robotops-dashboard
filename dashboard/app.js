/* =============================================================
 * RobotOps 관제 대시보드 프론트엔드 로직
 *
 * 담당 기능:
 *   1. WebSocket(/ws/robot-status)으로 로봇 상태 카드 실시간 갱신
 *   2. 장애 로그 진단 폼 → POST /diagnose/log
 *   3. 센서 이상탐지 폼 → POST /detect/sensor
 *   4. 야외 운행 위험도 폼 → POST /predict/outdoor-risk
 *   5. MLOps 상태 → GET /model-info + GET /metrics (10초 주기)
 *
 * 프레임워크 없이 바닐라 JS로 작성 (배포 빌드 과정이 필요 없음)
 * ============================================================= */

"use strict";

/* ---------- 공통 유틸 ---------- */

// 위험도 → 화면 표기(아이콘+한글)를 함께 쓴다. 색상만으로 의미를 전달하지 않기 위함.
const RISK_DISPLAY = {
  NORMAL: { cls: "normal", icon: "✅", label: "정상" },
  WARNING: { cls: "warning", icon: "⚠️", label: "경고" },
  DANGER: { cls: "danger", icon: "🚨", label: "위험" },
};

function riskDisplay(level) {
  return RISK_DISPLAY[level] || RISK_DISPLAY.WARNING;
}

// fetch 래퍼: JSON POST + 에러 처리
async function postJson(url, body) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(`API 오류 (${resp.status}): ${detail}`);
  }
  return resp.json();
}

function showResult(el, riskCls, html) {
  el.className = `result-box ${riskCls}`;
  el.innerHTML = html;
}

function showError(el, err) {
  showResult(el, "danger", `<div class="result-title">🚨 요청 실패</div>
    <div class="result-row">${err.message}</div>`);
}

/* ---------- 1. WebSocket 로봇 상태 실시간 표시 ---------- */

const wsIndicator = document.getElementById("ws-indicator");
const wsStatusText = document.getElementById("ws-status-text");
const robotCards = document.getElementById("robot-cards");

function connectWebSocket() {
  // http → ws, https → wss 프로토콜 자동 변환
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/robot-status`);

  ws.onopen = () => {
    wsIndicator.className = "ws-dot connected";
    wsStatusText.textContent = "실시간 연결됨";
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      renderRobots(data.robots || []);
    } catch (e) {
      console.error("로봇 상태 파싱 실패:", e);
    }
  };

  ws.onclose = () => {
    wsIndicator.className = "ws-dot disconnected";
    wsStatusText.textContent = "연결 끊김 — 3초 후 재연결";
    setTimeout(connectWebSocket, 3000); // 자동 재연결
  };

  ws.onerror = () => ws.close();
}

function renderRobots(robots) {
  if (!robots.length) {
    robotCards.innerHTML = '<p class="placeholder">수신된 로봇이 없습니다.</p>';
    return;
  }

  robotCards.innerHTML = robots.map((r) => {
    const risk = riskDisplay(r.risk_level);
    const batteryCls = r.battery_level < 10 ? "danger" : r.battery_level < 20 ? "warning" : "";
    const connected = r.connection_status === "connected";
    return `
      <div class="robot-card ${risk.cls}">
        <div class="robot-card-head">
          <span class="robot-id">${connected ? "🟢" : "🔴"} ${r.robot_id}</span>
          <span class="risk-badge ${risk.cls}">${risk.icon} ${risk.label}</span>
        </div>
        <div class="battery-bar">
          <div class="battery-fill ${batteryCls}" style="width:${r.battery_level}%"></div>
        </div>
        <div class="robot-row"><span>배터리</span><b>${r.battery_level}%</b></div>
        <div class="robot-row"><span>모드</span><b>${r.current_mode}</b></div>
        <div class="robot-row"><span>속도</span><b>${r.velocity} m/s</b></div>
        <div class="robot-row"><span>라이다</span><b>${r.lidar_status}</b></div>
        <div class="robot-row"><span>연결</span><b>${connected ? "connected" : "disconnected"}</b></div>
        ${r.last_error ? `<div class="robot-error">${r.last_error}</div>` : ""}
      </div>`;
  }).join("");
}

/* ---------- 2. 장애 로그 진단 ---------- */

const SAMPLE_LOGS = [
  "[ERROR] nav2_controller failed to compute path to goal",
  "[WARN] lidar scan timeout, no data received for 5 seconds",
  "[ERROR] TF transform unavailable from map to base_link",
  "[WARN] battery level below 20 percent, please return to dock",
  "[ERROR] colcon build failed due to missing dependency nav2_bringup",
  "[ERROR] docker container ros2_bringup exited with code 137",
  "[INFO] robot is operating normally",
];
let sampleIndex = 0;

document.getElementById("log-sample-btn").addEventListener("click", () => {
  // 클릭할 때마다 다른 샘플 로그를 순환하며 넣어준다 (시연용)
  document.getElementById("log-input").value = SAMPLE_LOGS[sampleIndex % SAMPLE_LOGS.length];
  sampleIndex += 1;
});

document.getElementById("diagnose-btn").addEventListener("click", async () => {
  const logText = document.getElementById("log-input").value.trim();
  const resultEl = document.getElementById("diagnose-result");

  if (!logText) {
    showResult(resultEl, "warning", `<div class="result-title">⚠️ 로그를 입력하세요</div>`);
    return;
  }

  try {
    const data = await postJson("/diagnose/log", { log_text: logText });
    const risk = riskDisplay(data.risk_level);
    const confPct = Math.round(data.confidence * 100);
    showResult(resultEl, risk.cls, `
      <div class="result-title">${risk.icon} ${data.error_type} <span class="risk-badge ${risk.cls}">${risk.label}</span></div>
      <div class="result-row">확신도(confidence): <b>${confPct}%</b></div>
      <div class="confidence-bar"><div class="confidence-fill" style="width:${confPct}%"></div></div>
      <div class="result-row">권장 조치: <b>${data.recommendation}</b></div>
      <div class="result-row">예측 모델: ${data.model_source === "ml_pipeline" ? "ML 파이프라인 (TF-IDF + LogisticRegression)" : "키워드 규칙 (폴백 모드)"}</div>
    `);
    refreshMlops(); // 예측 후 분포 통계 즉시 갱신
  } catch (err) {
    showError(resultEl, err);
  }
});

/* ---------- 3. 센서 이상탐지 ---------- */

document.getElementById("sensor-sample-btn").addEventListener("click", () => {
  // 위험 상황 샘플 값 (배터리 부족 + CO 높음 + 라이다 timeout)
  document.getElementById("s-battery").value = 8;
  document.getElementById("s-temp").value = 72;
  document.getElementById("s-humidity").value = 60;
  document.getElementById("s-co").value = 450;
  document.getElementById("s-current").value = 27;
  document.getElementById("s-lidar").value = "timeout";
});

document.getElementById("sensor-btn").addEventListener("click", async () => {
  const resultEl = document.getElementById("sensor-result");
  try {
    const data = await postJson("/detect/sensor", {
      battery_level: Number(document.getElementById("s-battery").value),
      temperature: Number(document.getElementById("s-temp").value),
      humidity: Number(document.getElementById("s-humidity").value),
      co_ppm: Number(document.getElementById("s-co").value),
      motor_current: Number(document.getElementById("s-current").value),
      lidar_status: document.getElementById("s-lidar").value,
    });
    const risk = riskDisplay(data.sensor_status);
    showResult(resultEl, risk.cls, `
      <div class="result-title">${risk.icon} 센서 상태: ${data.sensor_status} <span class="risk-badge ${risk.cls}">${risk.label}</span></div>
      <div class="result-row">판정 근거: <b>${data.reason}</b></div>
    `);
  } catch (err) {
    showError(resultEl, err);
  }
});

/* ---------- 4. 야외 운행 위험도 ---------- */

document.getElementById("outdoor-sample-btn").addEventListener("click", () => {
  // 악천후 샘플 값 (폭우 + 강풍)
  document.getElementById("o-weather").value = "storm";
  document.getElementById("o-rain").value = 35;
  document.getElementById("o-wind").value = 16;
  document.getElementById("o-pm25").value = 80;
});

document.getElementById("outdoor-btn").addEventListener("click", async () => {
  const resultEl = document.getElementById("outdoor-result");
  try {
    const data = await postJson("/predict/outdoor-risk", {
      weather: document.getElementById("o-weather").value,
      rainfall: Number(document.getElementById("o-rain").value),
      wind_speed: Number(document.getElementById("o-wind").value),
      pm25: Number(document.getElementById("o-pm25").value),
    });
    // GO/CAUTION/STOP → 화면 스타일 매핑
    const clsMap = { GO: "normal", CAUTION: "warning", STOP: "danger" };
    const iconMap = { GO: "✅", CAUTION: "⚠️", STOP: "⛔" };
    const cls = clsMap[data.operation_risk] || "warning";
    showResult(resultEl, cls, `
      <div class="result-title">${iconMap[data.operation_risk] || ""} ${data.operation_risk_label} (${data.operation_risk})</div>
      <div class="result-row">판정 근거: <b>${data.reason}</b></div>
    `);
  } catch (err) {
    showError(resultEl, err);
  }
});

/* ---------- 5. MLOps 상태 (모델 정보 + Prometheus 메트릭 파싱) ---------- */

async function refreshModelInfo() {
  try {
    const resp = await fetch("/model-info");
    const info = await resp.json();
    document.getElementById("m-name").textContent = info.model_name;
    document.getElementById("m-version").textContent =
      info.version + (info.is_fallback ? " (폴백)" : "");
    document.getElementById("m-f1").textContent =
      info.metrics && info.metrics.macro_f1 != null ? info.metrics.macro_f1 : "N/A";
  } catch (e) {
    console.error("model-info 조회 실패:", e);
  }
}

// Prometheus 텍스트 포맷에서 필요한 메트릭만 간단히 파싱한다.
// 예: fault_prediction_count_total{error_type="TF_ERROR"} 3.0
function parsePrometheusText(text) {
  let totalRequests = 0;
  const faultDist = {};

  for (const line of text.split("\n")) {
    if (line.startsWith("#") || !line.trim()) continue;

    if (line.startsWith("api_request_count_total")) {
      const value = parseFloat(line.split(" ").pop());
      if (!isNaN(value)) totalRequests += value;
    }

    if (line.startsWith("fault_prediction_count_total")) {
      const match = line.match(/error_type="([^"]+)"/);
      const value = parseFloat(line.split(" ").pop());
      if (match && !isNaN(value)) {
        faultDist[match[1]] = (faultDist[match[1]] || 0) + value;
      }
    }
  }
  return { totalRequests, faultDist };
}

async function refreshMetrics() {
  try {
    const resp = await fetch("/metrics");
    const { totalRequests, faultDist } = parsePrometheusText(await resp.text());

    document.getElementById("m-requests").textContent = Math.round(totalRequests).toLocaleString();

    const distEl = document.getElementById("m-distribution");
    const entries = Object.entries(faultDist).sort((a, b) => b[1] - a[1]);
    if (entries.length) {
      distEl.innerHTML = entries
        .map(([type, count]) => `<li><span>${type}</span><b>${Math.round(count)}회</b></li>`)
        .join("");
    }
  } catch (e) {
    console.error("metrics 조회 실패:", e);
  }
}

function refreshMlops() {
  refreshModelInfo();
  refreshMetrics();
}

/* ---------- 초기화 ---------- */
connectWebSocket();
refreshMlops();
setInterval(refreshMlops, 10000); // 10초마다 MLOps 상태 갱신
