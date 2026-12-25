from __future__ import annotations

import json

from .provider_config import ui_chat_presets
from .sentiment import REVIEW_REASON_KO


def app_html() -> str:
    html = r"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI Survey Insight</title>
  <style>
    :root {
      --bg: #eef2f4;
      --surface: #ffffff;
      --surface-soft: #f7f9fb;
      --surface-tint: #f2f8f6;
      --line: #cdd6df;
      --line-strong: #aebbc8;
      --text: #17212b;
      --muted: #657384;
      --accent: #256b5f;
      --accent-dark: #174e47;
      --accent-soft: #e4f2ef;
      --coral: #c95445;
      --coral-soft: #fae8e4;
      --violet: #6557d2;
      --violet-soft: #eceafd;
      --gold: #b36b12;
      --gold-soft: #fff0d8;
      --ink: #17212b;
      --blue: #285f9f;
      --blue-soft: #e8f0fb;
      --green: #17725d;
      --amber: #9a6700;
      --danger: #b42318;
      --shadow: 0 12px 28px rgba(28, 39, 49, 0.08);
      --shadow-soft: 0 1px 2px rgba(28, 39, 49, 0.08);
      --focus: 0 0 0 3px rgba(37, 107, 95, 0.15);
    }
    * { box-sizing: border-box; }
    [hidden] { display: none !important; }
    body {
      margin: 0;
      min-width: 320px;
      background: linear-gradient(180deg, #eef2f4 0%, #f8f4ef 100%);
      color: var(--text);
      font-family: "Inter", "Segoe UI", Arial, "Malgun Gothic", sans-serif;
      letter-spacing: 0;
    }
    header {
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.92);
      position: sticky;
      top: 0;
      z-index: 20;
      box-shadow: var(--shadow-soft);
      backdrop-filter: blur(14px);
    }
    .bar {
      max-width: 1360px;
      margin: 0 auto;
      padding: 13px 28px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }
    .brand-mark {
      width: 36px;
      height: 36px;
      border-radius: 8px;
      background: linear-gradient(135deg, var(--ink), var(--accent-dark));
      color: #fff;
      display: grid;
      place-items: center;
      font-weight: 800;
      font-size: 13px;
      letter-spacing: 0;
      box-shadow: inset 0 -10px 20px rgba(255, 255, 255, 0.08);
      flex: 0 0 auto;
    }
    h1 {
      margin: 0;
      font-size: 18px;
      line-height: 1.3;
      font-weight: 700;
    }
    .subtitle {
      margin: 2px 0 0;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.3;
    }
    main {
      max-width: 1360px;
      margin: 0 auto;
      padding: 22px 28px 34px;
    }
    .layout {
      display: grid;
      grid-template-columns: minmax(300px, 372px) minmax(0, 1fr);
      gap: 18px;
      align-items: start;
    }
    section, aside {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      overflow: hidden;
    }
    aside {
      position: sticky;
      top: 84px;
    }
    .panel-head {
      padding: 15px 18px;
      border-bottom: 1px solid var(--line);
      background: var(--surface-soft);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }
    .panel-head h2 {
      margin: 0;
      font-size: 14px;
      line-height: 1.3;
      font-weight: 700;
    }
    .panel-body { padding: 18px; }
    .stack { display: grid; gap: 13px; }
    .row {
      display: flex;
      gap: 9px;
      align-items: center;
      flex-wrap: wrap;
    }
    label {
      display: block;
      margin-bottom: 6px;
      font-size: 12px;
      color: var(--muted);
      font-weight: 700;
      letter-spacing: 0;
    }
    input[type="text"], input[type="password"], input[type="file"], select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      color: var(--text);
      font-size: 14px;
      padding: 10px 11px;
      min-height: 40px;
      transition: border-color 0.15s ease, box-shadow 0.15s ease, background-color 0.15s ease;
    }
    input[type="text"]:focus, input[type="password"]:focus, input[type="file"]:focus, select:focus {
      border-color: var(--accent);
      box-shadow: var(--focus);
      outline: none;
    }
    select[multiple] { min-height: 118px; }
    #providerSettings {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--surface-tint);
      padding: 12px;
    }
    .check-option {
      display: grid;
      grid-template-columns: 18px minmax(0, 1fr);
      gap: 9px;
      align-items: start;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 11px;
      background: #fff;
    }
    .check-option input {
      width: 16px;
      height: 16px;
      margin: 2px 0 0;
      accent-color: var(--accent);
    }
    .check-option label {
      margin: 0 0 3px;
      color: var(--text);
      font-size: 13px;
    }
    .check-option p {
      margin: 0;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.45;
    }
    button, .download-link {
      border: 1px solid transparent;
      border-radius: 6px;
      padding: 10px 13px;
      font-size: 14px;
      font-weight: 700;
      line-height: 1.2;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 40px;
      white-space: nowrap;
      transition: background-color 0.15s ease, border-color 0.15s ease, transform 0.12s ease;
    }
    button.primary {
      background: var(--accent-dark);
      color: #fff;
    }
    button.primary:hover:not(:disabled) {
      background: var(--accent);
      transform: translateY(-1px);
    }
    button.secondary, .download-link {
      background: #fff;
      color: var(--accent-dark);
      border-color: var(--line-strong);
    }
    button.secondary:hover:not(:disabled), .download-link:hover {
      border-color: var(--accent);
      background: var(--accent-soft);
    }
    button:disabled {
      cursor: not-allowed;
      opacity: 0.55;
    }
    .status {
      font-size: 12px;
      color: var(--muted);
      min-height: 18px;
      line-height: 1.45;
    }
    .status.error { color: var(--danger); }
    .status.ok { color: var(--green); }
    .analysis-progress {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 11px 12px;
      background: var(--surface-soft);
      box-shadow: var(--shadow-soft);
    }
    .analysis-progress-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 8px;
      color: var(--text);
      font-size: 12px;
      font-weight: 700;
    }
    .analysis-progress-value {
      color: var(--accent-dark);
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }
    .analysis-progress-track {
      height: 10px;
      overflow: hidden;
      border-radius: 999px;
      background: #dfe6eb;
    }
    .analysis-progress-fill {
      position: relative;
      width: 0;
      height: 100%;
      overflow: hidden;
      border-radius: inherit;
      background: linear-gradient(90deg, var(--accent-dark), var(--accent));
      transition: width 0.7s ease;
    }
    .analysis-progress-fill::after {
      content: "";
      position: absolute;
      inset: 0;
      width: 45%;
      background: linear-gradient(90deg, transparent, rgba(255,255,255,0.55), transparent);
      animation: progress-shimmer 1.4s linear infinite;
    }
    .analysis-progress-hint {
      margin-top: 7px;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.4;
    }
    .analysis-progress.complete .analysis-progress-fill {
      background: var(--green);
    }
    .analysis-progress.complete .analysis-progress-fill::after,
    .analysis-progress.error .analysis-progress-fill::after {
      display: none;
    }
    .analysis-progress.error {
      border-color: rgba(180, 35, 24, 0.35);
      background: #fff7f6;
    }
    .analysis-progress.error .analysis-progress-fill {
      background: var(--danger);
    }
    @keyframes progress-shimmer {
      from { transform: translateX(-120%); }
      to { transform: translateX(260%); }
    }
    @media (prefers-reduced-motion: reduce) {
      .analysis-progress-fill { transition: none; }
      .analysis-progress-fill::after { animation: none; }
    }
    .metrics {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr));
      gap: 11px;
      margin-bottom: 18px;
    }
    .metric {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 13px;
      background: var(--surface-soft);
      box-shadow: var(--shadow-soft);
    }
    .metric .label {
      color: var(--muted);
      font-size: 12px;
      margin-bottom: 6px;
    }
    .metric .value {
      font-size: 21px;
      font-weight: 700;
      line-height: 1.2;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }
    th, td {
      border-bottom: 1px solid var(--line);
      padding: 10px 9px;
      text-align: left;
      vertical-align: top;
    }
    th {
      color: #344054;
      background: #eef3f6;
      font-weight: 700;
      position: sticky;
      top: 0;
      z-index: 1;
    }
    .table-wrap {
      max-height: 420px;
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
    }
    .pill {
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      padding: 3px 8px;
      font-size: 12px;
      font-weight: 700;
      background: var(--accent-soft);
      color: var(--accent-dark);
      line-height: 1.3;
    }
    .pill.warn {
      background: #fff4d6;
      color: var(--amber);
    }
    .tabs {
      display: flex;
      gap: 4px;
      border-bottom: 1px solid var(--line);
      padding: 10px 10px 0;
      background: var(--surface-soft);
      overflow-x: auto;
    }
    .tab {
      border: 1px solid transparent;
      background: transparent;
      color: var(--muted);
      border-radius: 6px 6px 0 0;
      min-height: 38px;
      padding: 9px 12px;
    }
    .tab.active {
      color: var(--text);
      background: #fff;
      border-color: var(--line);
      border-bottom-color: #fff;
    }
    .tab-panel { display: none; padding: 18px; }
    .tab-panel.active { display: block; }
    .topic-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 13px;
    }
    .topic {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
      background: #fff;
      box-shadow: var(--shadow-soft);
      border-top: 3px solid var(--accent);
    }
    .topic h3 {
      margin: 0 0 8px;
      font-size: 15px;
      line-height: 1.3;
    }
    .topic p {
      margin: 0 0 8px;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .explain-box {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 13px;
      background: var(--surface-soft);
      margin-bottom: 12px;
    }
    .dashboard {
      display: grid;
      gap: 14px;
      margin-bottom: 16px;
    }
    .hero-insight {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
      gap: 14px;
      border: 1px solid rgba(23, 33, 43, 0.12);
      border-radius: 8px;
      background:
        linear-gradient(135deg, rgba(23, 33, 43, 0.96) 0%, rgba(37, 107, 95, 0.94) 58%, rgba(179, 107, 18, 0.88) 100%);
      padding: 18px;
      box-shadow: 0 18px 36px rgba(23, 33, 43, 0.15);
      color: #fff;
    }
    .hero-insight .eyebrow,
    .dashboard-section .eyebrow {
      margin: 0 0 6px;
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
    }
    .hero-insight .eyebrow {
      color: rgba(255, 255, 255, 0.74);
    }
    .hero-number {
      display: flex;
      align-items: baseline;
      gap: 6px;
      margin: 0 0 8px;
      color: #fff;
    }
    .hero-number strong {
      font-size: 42px;
      line-height: 1;
      letter-spacing: 0;
    }
    .hero-number span {
      font-size: 18px;
      font-weight: 700;
    }
    .hero-copy {
      margin: 0;
      color: rgba(255, 255, 255, 0.86);
      font-size: 14px;
      line-height: 1.55;
    }
    .hero-insight .pill {
      background: rgba(255, 255, 255, 0.16);
      color: #fff;
      border: 1px solid rgba(255, 255, 255, 0.22);
    }
    .decision-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr));
      gap: 10px;
    }
    .decision-card,
    .dashboard-section,
    .priority-item {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      box-shadow: var(--shadow-soft);
    }
    .decision-card {
      padding: 12px;
      min-height: 128px;
      border-top: 4px solid var(--line-strong);
    }
    .decision-card.wide { border-top-color: var(--blue); }
    .decision-card.recommended {
      border-color: rgba(37, 107, 95, 0.38);
      background: var(--surface-tint);
      border-top-color: var(--accent);
    }
    .decision-card.detailed { border-top-color: var(--violet); }
    .decision-card h3,
    .dashboard-section h3 {
      margin: 0 0 7px;
      font-size: 14px;
      line-height: 1.3;
    }
    .decision-card p,
    .dashboard-section p,
    .priority-item p {
      margin: 0;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .dashboard-section {
      padding: 14px;
    }
    .score-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr));
      gap: 10px;
      margin-top: 10px;
    }
    .score-card {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px;
      background: var(--surface-soft);
    }
    .score-card:nth-child(2) .bar-fill { background: var(--violet); }
    .score-card:nth-child(3) .bar-fill { background: var(--gold); }
    .score-card:nth-child(4) .bar-fill { background: var(--coral); }
    .score-card .score-head {
      display: flex;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 8px;
      color: #344054;
      font-size: 12px;
      font-weight: 700;
    }
    .bar-track {
      height: 7px;
      border-radius: 999px;
      background: #dfe7ee;
      overflow: hidden;
      margin-bottom: 7px;
    }
    .bar-fill {
      height: 100%;
      width: 0%;
      border-radius: inherit;
      background: var(--accent);
    }
    .priority-list {
      display: grid;
      gap: 10px;
      margin-top: 10px;
    }
    .priority-item {
      padding: 12px;
      display: grid;
      grid-template-columns: 1fr;
      gap: 8px;
      border-left: 4px solid var(--accent);
    }
    .priority-item.negative { border-left-color: var(--danger); }
    .priority-item.mixed { border-left-color: var(--amber); }
    .priority-item.positive { border-left-color: var(--green); }
    .priority-item.neutral { border-left-color: var(--violet); }
    .topic-table-wrap {
      overflow-x: auto;
      margin-top: 10px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
    }
    .topic-table {
      min-width: 660px;
      border-collapse: collapse;
      width: 100%;
      font-size: 13px;
    }
    .topic-table th {
      background: #17212b;
      color: #fff;
      font-weight: 700;
    }
    .topic-table th,
    .topic-table td {
      padding: 11px 12px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      vertical-align: top;
      line-height: 1.45;
    }
    .topic-table tr:last-child td { border-bottom: 0; }
    .topic-table .topic-name {
      color: #17212b;
      font-weight: 800;
      min-width: 150px;
    }
    .topic-table .topic-keywords {
      min-width: 110px;
    }
    .topic-table .topic-sentiment {
      min-width: 230px;
    }
    .topic-table .topic-evidence {
      color: var(--muted);
      min-width: 160px;
    }
    .sentiment-detail {
      display: grid;
      gap: 7px;
      padding: 9px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--surface-soft);
    }
    .priority-item .sentiment-detail {
      background: #fff;
    }
    .sentiment-detail p {
      margin: 0;
      color: #344054;
      font-size: 12px;
      line-height: 1.45;
    }
    .sentiment-bars {
      display: grid;
      gap: 6px;
    }
    .sentiment-meter {
      display: grid;
      grid-template-columns: 62px 1fr minmax(78px, max-content);
      gap: 8px;
      align-items: center;
      color: var(--muted);
      font-size: 11px;
      font-weight: 700;
    }
    .sentiment-meter-track {
      height: 6px;
      border-radius: 999px;
      background: #dfe7ee;
      overflow: hidden;
    }
    .sentiment-meter-fill {
      height: 100%;
      width: 0%;
      border-radius: inherit;
      background: var(--accent);
    }
    .sentiment-meter-fill.negative { background: var(--danger); }
    .sentiment-meter-fill.mixed { background: var(--amber); }
    .sentiment-meter-fill.positive { background: var(--green); }
    .sentiment-evidence {
      display: flex;
      gap: 5px;
      flex-wrap: wrap;
    }
    .priority-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 10px;
      flex-wrap: wrap;
    }
    .priority-body {
      display: grid;
      gap: 8px;
      min-width: 0;
    }
    .priority-head h4 {
      margin: 0;
      font-size: 14px;
      line-height: 1.3;
    }
    .meta-line {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .detail-panel summary {
      cursor: pointer;
      color: var(--accent-dark);
      font-size: 13px;
      font-weight: 700;
      padding: 4px 0;
    }
    .detail-panel[open] summary {
      margin-bottom: 8px;
    }
    .explain-box h3, .topic h4 {
      margin: 0 0 6px;
      font-size: 13px;
      line-height: 1.3;
      font-weight: 700;
    }
    .explain-box p, .topic .plain-note {
      margin: 0;
      color: #344054;
      font-size: 13px;
      line-height: 1.5;
    }
    .topic h4 {
      margin-top: 10px;
    }
    .tab-toolbar {
      justify-content: space-between;
      align-items: flex-start;
      margin-bottom: 12px;
    }
    .tab-title {
      margin: 0 0 4px;
      font-size: 14px;
      line-height: 1.3;
    }
    .history-list {
      display: grid;
      gap: 10px;
    }
    .history-item {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 13px;
      background: #fff;
      display: grid;
      gap: 8px;
      box-shadow: var(--shadow-soft);
    }
    .history-item h3 {
      margin: 0;
      font-size: 14px;
      line-height: 1.3;
    }
    .history-meta {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.4;
    }
    .history-summary {
      margin: 0;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.5;
    }
    .history-actions {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    button.danger {
      background: #fff;
      color: #b42318;
      border-color: #f0b4ad;
    }
    .trust-note {
      border: 1px solid #b8d6d1;
      border-radius: 8px;
      padding: 11px 12px;
      background: #f1faf8;
      color: #344054;
      font-size: 12px;
      line-height: 1.5;
    }
    .trust-note strong { color: var(--accent-dark); }
    .reps {
      margin: 8px 0 0;
      padding-left: 18px;
      color: #344054;
      font-size: 13px;
      line-height: 1.45;
    }
    .empty {
      border: 1px dashed var(--line);
      border-radius: 8px;
      padding: 28px;
      text-align: center;
      color: var(--muted);
      background: var(--surface-soft);
    }
    @media (max-width: 860px) {
      .layout { grid-template-columns: 1fr; }
      aside { position: static; }
      .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .hero-insight { grid-template-columns: 1fr; }
      .decision-grid, .score-grid { grid-template-columns: 1fr; }
      main, .bar { padding-left: 14px; padding-right: 14px; }
    }
    @media (max-width: 520px) {
      .metrics { grid-template-columns: 1fr; }
      .row { align-items: stretch; }
      button, .download-link { width: 100%; }
    }
  </style>
</head>
<body>
  <header>
    <div class="bar">
      <div class="brand">
        <div class="brand-mark">AI</div>
        <div>
          <h1>AI Survey Insight</h1>
          <p class="subtitle">토픽모델링 · 감정 신호 · 보고서 자동화</p>
        </div>
      </div>
      <span id="apiState" class="pill">서버 확인 중</span>
    </div>
  </header>
  <main>
    <div class="layout">
      <aside>
        <div class="panel-head"><h2>분석 입력</h2></div>
        <div class="panel-body stack">
          <div class="trust-note">
            <strong>로컬 기본 분석</strong>은 외부 AI로 텍스트를 보내지 않지만, 업로드 원본과 분석 결과는 기본적으로 로컬 <code>out/app.db</code>에 저장됩니다. 외부 AI를 선택하면 마스킹된 응답 또는 대표 의견이 그 AI 회사로 전송될 수 있습니다. 결과와 처리 우선도는 자동 판정이 아니라 담당자 검토용 보조정보입니다.
          </div>
          <div>
            <label for="projectName">프로젝트명</label>
            <input id="projectName" type="text" value="설문 자유응답 분석" />
          </div>
          <div>
            <label for="surveyPeriod">조사 기간(적으면 보고서에 실립니다)</label>
            <input id="surveyPeriod" type="text" maxlength="100" placeholder="예: 2026.11.3.~11.14." />
          </div>
          <div>
            <label for="fileInput">설문 파일</label>
            <input id="fileInput" type="file" accept=".xlsx,.xlsm,.csv,.txt" />
          </div>
          <button id="uploadBtn" class="primary">업로드</button>
          <div id="uploadStatus" class="status" role="status"></div>
          <div id="sheetField" hidden>
            <label for="sheetName">시트</label>
            <select id="sheetName"></select>
          </div>
          <div id="uploadNotes" class="trust-note" hidden></div>
          <div>
            <label for="textColumn">자유응답 컬럼</label>
            <select id="textColumn" disabled></select>
          </div>
          <div>
            <label for="groupColumns">그룹 컬럼</label>
            <select id="groupColumns" multiple disabled></select>
          </div>
          <div>
            <label for="llmProvider">선택적 외부 AI 보강</label>
            <select id="llmProvider">
              <option value="">사용 안 함</option>
              <option value="gemini">Gemini</option>
              <option value="claude">Claude</option>
              <option value="openai">OpenAI</option>
              <option value="azure_openai">Azure OpenAI</option>
              <option value="custom">OpenAI 호환 서버</option>
            </select>
          </div>
          <div class="trust-note">
            <label><input id="localEmbeddings" type="checkbox" style="width:auto" disabled /> 로컬 의미 모델 함께 비교</label>
            <p id="localModelStatus">설치된 한국어 지원 의미 모델을 확인 중입니다.</p>
          </div>
          <div id="providerSettings" class="stack">
            <div class="trust-note"><strong>외부 전송 안내</strong><br />아래 preset은 예시이며 현재 제공을 보장하지 않습니다. 직접 모델명을 입력할 수 있습니다. API 키는 요청 중에만 사용하고 저장하지 않으며, 호출 실패 시 로컬 분석으로 돌아갑니다.</div>
            <div class="trust-note">
              <label><input id="externalTransferConfirmed" type="checkbox" style="width:auto" /> 마스킹된 응답·대표 의견이 고른 AI 회사로 전송될 수 있으며 조직의 위탁처리·국외 이전·보존 정책을 확인했습니다.</label>
            </div>
            <div id="baseUrlField">
              <label for="llmBaseUrl">Endpoint / Base URL</label>
              <input id="llmBaseUrl" type="text" autocomplete="off" placeholder="Azure: https://리소스.openai.azure.com / 호환 서버: https://host/v1" />
            </div>
            <div id="modelSelectField">
              <label for="llmModelSelect">세부 모델</label>
              <select id="llmModelSelect"></select>
            </div>
            <div id="llmModelCustomField">
              <label for="llmModel">직접 입력 모델명 또는 배포명</label>
              <input id="llmModel" type="text" autocomplete="off" placeholder="OpenAI: gpt-5.5 / Azure: chat deployment name" />
            </div>
            <div id="embeddingModelField">
              <label for="embeddingModel">Embedding 모델 또는 배포명</label>
              <input id="embeddingModel" type="text" autocomplete="off" placeholder="OpenAI: text-embedding-3-small / Azure: embedding deployment name" />
            </div>
            <div id="azureVersionField">
              <label for="azureApiVersion">Azure API Version</label>
              <input id="azureApiVersion" type="text" autocomplete="off" value="2024-10-21" />
            </div>
            <div>
              <label for="llmApiKey">외부 AI의 API 키</label>
              <input id="llmApiKey" type="password" autocomplete="off" placeholder="토픽 임베딩/감정/해석 실행 시에만 전송, 저장하지 않음" />
            </div>
          </div>
          <button id="runBtn" class="primary" disabled>분석 실행</button>
          <div id="runStatus" class="status"></div>
          <div id="analysisProgress" class="analysis-progress" hidden>
            <div class="analysis-progress-meta">
              <span id="analysisProgressLabel">분석 준비 중</span>
              <span id="analysisProgressValue" class="analysis-progress-value">예상 0%</span>
            </div>
            <div
              id="analysisProgressBar"
              class="analysis-progress-track"
              role="progressbar"
              aria-labelledby="analysisProgressLabel"
              aria-valuemin="0"
              aria-valuemax="100"
              aria-valuenow="0"
            >
              <div id="analysisProgressFill" class="analysis-progress-fill"></div>
            </div>
            <div id="analysisProgressHint" class="analysis-progress-hint">진행률은 경과 시간에 따른 예상치이며, 실제 완료 여부는 서버 응답으로 확인합니다.</div>
          </div>
          <div class="row">
            <button id="excelBtn" class="secondary" disabled>Excel 생성</button>
            <button id="wordBtn" class="secondary" disabled>Word 생성</button>
            <button id="powerpointBtn" class="secondary" disabled>PowerPoint 생성</button>
          </div>
          <div id="downloadLinks" class="row"></div>
          <button id="reviewBtn" class="secondary" disabled>담당자 검토 기록</button>
          <div id="reviewStatus" class="status">분석 후 담당자 검토를 기록하세요.</div>
        </div>
      </aside>
      <section>
        <div class="tabs">
          <button class="tab active" data-tab="profile">컬럼 프로파일</button>
          <button class="tab" data-tab="recommendation">토픽 권장안</button>
          <button class="tab" data-tab="topics">분석 결과</button>
          <button class="tab" data-tab="history">분석 이력</button>
        </div>
        <div id="profile" class="tab-panel active">
          <div id="profileSummary" class="metrics"></div>
          <div id="profileTable" class="empty">업로드된 데이터가 없습니다.</div>
        </div>
        <div id="recommendation" class="tab-panel">
          <div id="recommendationSummary" class="metrics"></div>
          <div id="recommendationExplanation"></div>
          <div id="candidateTable" class="empty">분석 결과가 없습니다.</div>
        </div>
        <div id="topics" class="tab-panel">
          <div id="topicEditStatus" class="status" role="status"></div>
          <div id="topicList" class="empty">토픽 결과가 없습니다.</div>
          <section id="groupSection" class="dashboard-section" style="margin-top:24px" hidden>
            <h3>집단별 응답 건수</h3>
            <p id="groupNote"></p>
            <div id="groupTables"></div>
          </section>
          <section class="dashboard-section" style="margin-top:24px">
            <h3>응답별 토픽·감정 근거</h3>
            <p>개인정보를 가린 응답과 감정 근거를 확인합니다. 엉뚱한 토픽에 든 응답은 골라서 다른 토픽이나 새 토픽으로 옮길 수 있습니다.</p>
            <div class="row">
              <label for="documentTopic">토픽</label>
              <select id="documentTopic"><option value="">전체</option></select>
              <label for="documentSentiment">감정</label>
              <select id="documentSentiment"><option value="">전체</option><option value="positive">긍정</option><option value="neutral">중립</option><option value="unknown">판단 못함</option><option value="negative">부정</option><option value="mixed">혼합</option></select>
              <button id="documentLoadBtn" class="secondary" type="button">응답 확인</button>
            </div>
            <div id="moveTools" class="row" hidden>
              <label for="moveTarget">고른 응답을 옮길 곳</label>
              <select id="moveTarget"></select>
              <button id="moveBtn" class="secondary" type="button" disabled>옮기기</button>
            </div>
            <div id="moveStatus" class="status" role="status"></div>
            <div id="documentRows" role="region" aria-label="응답별 분석 결과" aria-live="polite" class="empty">분석 후 응답을 확인할 수 있습니다.</div>
            <div class="row"><button id="documentPrev" class="secondary" type="button" disabled>이전</button><span id="documentPage"></span><button id="documentNext" class="secondary" type="button" disabled>다음</button></div>
          </section>
        </div>
        <div id="history" class="tab-panel">
          <div class="row tab-toolbar">
            <div>
              <h2 class="tab-title">분석 이력</h2>
              <div id="historyStatus" class="status">최근 분석 이력을 확인 중입니다.</div>
            </div>
            <button id="historyRefreshBtn" class="secondary" type="button">새로고침</button>
          </div>
          <div class="trust-note">분석 결과를 지우면 그 결과와 만들어 둔 보고서 파일이 함께 지워집니다. 원본을 지우면 그 파일로 한 분석과 보고서가 모두 지워집니다. 내려받아 복사한 파일은 자동으로 삭제되지 않습니다.</div>
          <div id="historyList" class="empty">최근 분석 이력을 확인 중입니다.</div>
        </div>
      </section>
    </div>
  </main>
  <script>
    const state = { datasetId: null, profile: null, runId: null, recommendation: null, historyLoaded: false, reviewStatusByRun: {} };
    let analysisProgressTimer = null;
    let analysisProgressStartedAt = 0;
    let documentOffset = 0;
    let documentRequestVersion = 0;
    let groupRequestVersion = 0;
    const $ = (id) => document.getElementById(id);
    const fmt = (value) => value === null || value === undefined || value === "" ? "-" : String(value);
    // 정수로 반올림하면 네 감정의 합이 102%로 보이기도 해 소수 첫째 자리까지 쓴다.
    const pct = (value) => `${Math.round((Number(value) || 0) * 1000) / 10}%`;
    const MODEL_OPTIONS = __MODEL_OPTIONS__;
    const REVIEW_REASONS = __REVIEW_REASONS__;

    document.querySelectorAll(".tab").forEach((button) => {
      button.addEventListener("click", () => {
        activateTab(button.dataset.tab);
      });
    });

    $("uploadBtn").addEventListener("click", () => uploadDataset());
    $("sheetName").addEventListener("change", () => uploadDataset($("sheetName").value));
    $("runBtn").addEventListener("click", runAnalysis);
    $("excelBtn").addEventListener("click", () => createExport("excel"));
    $("wordBtn").addEventListener("click", () => createExport("word"));
    $("powerpointBtn").addEventListener("click", () => createExport("powerpoint"));
    $("reviewBtn").addEventListener("click", recordHumanReview);
    $("topicList").addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.dataset.renameTopic) renameTopic(button.dataset.renameTopic);
      if (button.dataset.mergeTopic) mergeTopic(button.dataset.mergeTopic);
      if (button.dataset.excludeTopic) excludeTopic(button.dataset.excludeTopic);
    });
    $("recommendationExplanation").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-candidate]");
      if (!button) return;
      if (!window.confirm("이 대안으로 바꿀까요? 토픽 이름을 고쳤다면 그 수정은 옮겨지지 않습니다.")) return;
      editTopics("select_candidate", { candidate_id: button.dataset.candidate }, "고른 대안으로 바꿨습니다.");
    });
    $("historyRefreshBtn").addEventListener("click", () => loadRecentProjects(true));
    $("documentLoadBtn").addEventListener("click", () => loadDocuments(0));
    $("documentTopic").addEventListener("change", () => loadDocuments(0));
    $("documentSentiment").addEventListener("change", () => loadDocuments(0));
    $("documentPrev").addEventListener("click", () => loadDocuments(Math.max(0, documentOffset - 25)));
    $("documentNext").addEventListener("click", () => loadDocuments(documentOffset + 25));
    $("documentRows").addEventListener("change", () => { $("moveBtn").disabled = !pickedDocuments().length; });
    $("moveBtn").addEventListener("click", moveResponses);
    $("llmProvider").addEventListener("change", updateProviderSettings);
    $("llmModelSelect").addEventListener("change", syncModelSelection);

    checkHealth();
    checkAnalysisCapabilities();
    loadRecentProjects();
    updateProviderSettings();

    async function checkHealth() {
      try {
        const res = await fetch("/health");
        if (!res.ok) throw new Error("health failed");
        $("apiState").textContent = "서버 연결됨";
        $("apiState").className = "pill";
      } catch (err) {
        $("apiState").textContent = "서버 연결 안 됨: 프로그램이 켜져 있는지 확인하세요";
        $("apiState").className = "pill warn";
      }
    }

    async function checkAnalysisCapabilities() {
      try {
        const capabilities = await readJson(await fetch("/analysis-capabilities"));
        const ready = !!(capabilities.local_embeddings || {}).available;
        $("localEmbeddings").disabled = !ready;
        $("localEmbeddings").checked = ready;
        prepareLocalModel();
        $("localModelStatus").textContent = ready
          ? "Multilingual E5 준비 완료. 문장의 의미를 이 PC에서 분석하며 응답을 외부에 전송하지 않습니다."
          : "의미 모델이 설치되지 않아 같은 낱말이 나오는 응답끼리만 묶습니다. 문장으로 쓴 응답은 주제가 섞이기 쉬우니 README의 '로컬 의미 모델 설치'를 한 번 해 두는 것을 권합니다.";
      } catch (error) {
        $("localModelStatus").textContent = "형태소 기반 토픽모델을 사용합니다.";
      }
    }

    async function loadRecentProjects(force = false) {
      if (state.historyLoaded && !force) return;
      state.historyLoaded = true;
      setBusy("historyRefreshBtn", true);
      setStatus("historyStatus", "최근 분석 이력 확인 중", "");
      setHistoryEmpty("최근 분석 이력을 확인 중입니다.");
      try {
        const res = await fetch("/projects/recent");
        if (res.status === 404) {
          setStatus("historyStatus", "이력 API가 아직 연결되지 않았습니다.", "");
          setHistoryEmpty("최근 분석 이력이 없습니다.");
          return;
        }
        const payload = await readJson(res);
        const projects = normalizeRecentProjects(payload);
        renderHistory(projects);
        setStatus("historyStatus", projects.length ? `${projects.length}건의 최근 분석` : "최근 분석 이력이 없습니다.", projects.length ? "ok" : "");
      } catch (err) {
        setStatus("historyStatus", "최근 분석 이력을 불러올 수 없습니다.", "");
        setHistoryEmpty("최근 분석 이력이 없습니다.");
      } finally {
        setBusy("historyRefreshBtn", false);
      }
    }

    async function uploadDataset(sheetName = "") {
      const file = $("fileInput").files[0];
      if (!file) return setStatus("uploadStatus", "파일을 선택하세요.", "error");
      // 올리기에 실패하면 앞 파일로 분석이 돌거나 앞 결과가 새 파일 것처럼 보이지 않게 먼저 비운다.
      state.datasetId = null;
      state.profile = null;
      $("runBtn").disabled = true;
      $("uploadNotes").hidden = true;
      if (!sheetName) $("sheetField").hidden = true;
      clearCurrentRun();
      clearProfile();
      setBusy("uploadBtn", true);
      setStatus("uploadStatus", "업로드 중", "");
      try {
        const sheet = sheetName ? `&sheet_name=${encodeURIComponent(sheetName)}` : "";
        const url = `/datasets/upload?filename=${encodeURIComponent(file.name)}${sheet}`;
        const res = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": file.type || "application/octet-stream" },
          body: file
        });
        const payload = await readJson(res);
        state.datasetId = payload.dataset_id;
        state.profile = payload.profile;
        renderProfile(payload.profile);
        setStatus("uploadStatus", `업로드 완료: ${file.name}, ${payload.profile.row_count}행, ${payload.profile.column_count}컬럼. 자유응답 컬럼을 확인하고 분석 실행을 누르세요.`, "ok");
        $("runBtn").disabled = false;
        activateTab("profile");
        prepareLocalModel();
      } catch (err) {
        setStatus("uploadStatus", err.message, "error");
      } finally {
        setBusy("uploadBtn", false);
      }
    }

    // 열을 고르는 동안 의미 모델을 읽어 둔다. 실패해도 분석할 때 다시 읽으므로 알리지 않는다.
    function prepareLocalModel() {
      if (state.datasetId && $("localEmbeddings").checked) fetch("/local-embeddings/prepare", { method: "POST" }).catch(() => {});
    }

    async function runAnalysis() {
      if (!state.datasetId) return;
      const selectedProvider = $("llmProvider").value;
      if (selectedProvider && !$("externalTransferConfirmed").checked) {
        return setStatus("runStatus", "외부 AI로 전송될 수 있는 데이터와 조직 정책을 확인한 뒤 체크해 주세요.", "error");
      }
      clearCurrentRun();
      const requestedDataset = state.datasetId;
      setBusy("runBtn", true);
      $("runBtn").textContent = "분석 중…";
      $("runBtn").setAttribute("aria-busy", "true");
      setStatus("runStatus", "분석 중입니다. 잠시만 기다려 주세요.", "");
      startAnalysisProgress();
      try {
        const body = {
          dataset_id: state.datasetId,
          project_name: $("projectName").value.trim() || "설문 자유응답 분석",
          survey_period: $("surveyPeriod").value.trim() || null,
          text_column: $("textColumn").value || null,
          group_columns: Array.from($("groupColumns").selectedOptions).map((option) => option.value),
          local_embeddings: $("localEmbeddings").checked,
          llm_provider: selectedProvider || null,
          llm_api_key: $("llmApiKey").value || null,
          llm_base_url: $("llmBaseUrl").value || null,
          llm_model: selectedChatModel(),
          embedding_model: $("llmProvider").value === "claude" ? null : $("embeddingModel").value || null,
          azure_api_version: $("azureApiVersion").value || null,
          external_transfer_confirmed: selectedProvider ? $("externalTransferConfirmed").checked : null,
        };
        $("llmApiKey").value = "";
        const res = await fetch("/model-runs?compact=true", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        });
        const payload = await readJson(res);
        if (requestedDataset !== state.datasetId) {
          resetAnalysisProgress();
          setStatus("runStatus", "분석하는 동안 다른 파일을 올려 앞 결과는 표시하지 않았습니다. 분석 이력에서 볼 수 있습니다.", "");
          return;
        }
        state.runId = payload.run_id;
        state.recommendation = payload.recommendation;
        renderRecommendation(payload.recommendation);
        renderTopics(payload.recommendation.recommended.topics || []);
        activateTab("recommendation");
        const privacyCount = Number(payload.privacy_review_flag_count || 0);
        const privacyMessage = privacyCount ? ` · 개인정보 문맥 검토 필요 ${privacyCount}건` : "";
        setStatus("runStatus", `분석 완료: ${payload.recommendation.mode}, 유효 ${payload.recommendation.sentiment_summary?.analysis_unit === "context_segment" ? "맥락 구간" : "응답"} ${payload.recommendation.valid_response_count}건${privacyMessage}`, "ok");
        $("excelBtn").disabled = false;
        $("wordBtn").disabled = false;
        $("powerpointBtn").disabled = false;
        $("reviewBtn").disabled = false;
        setStatus("reviewStatus", "아직 담당자 검토가 기록되지 않았습니다.", "");
        completeAnalysisProgress();
      } catch (err) {
        failAnalysisProgress();
        setStatus("runStatus", err.message, "error");
      } finally {
        $("runBtn").disabled = !state.datasetId;
        $("runBtn").textContent = "분석 실행";
        $("runBtn").removeAttribute("aria-busy");
      }
    }

    async function createExport(type) {
      if (!state.runId) return;
      const button = type === "excel" ? $("excelBtn") : type === "word" ? $("wordBtn") : $("powerpointBtn");
      setBusy(button.id, true);
      try {
        const res = await fetch("/exports", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ run_id: state.runId, type })
        });
        const payload = await readJson(res);
        const a = document.createElement("a");
        a.className = "download-link";
        a.dataset.type = type;
        $("downloadLinks").querySelectorAll(`[data-type="${type}"]`).forEach((old) => old.remove());
        a.href = payload.download_url;
        a.textContent = type === "excel" ? "Excel 다운로드" : type === "word" ? "Word 다운로드" : "PowerPoint 다운로드";
        $("downloadLinks").appendChild(a);
      } catch (err) {
        setStatus("runStatus", err.message, "error");
      } finally {
        setBusy(button.id, false);
      }
    }

    function renderProfile(profile) {
      const sheets = profile.sheet_names || [];
      $("sheetField").hidden = sheets.length < 2;
      $("sheetName").innerHTML = "";
      sheets.forEach((name) => $("sheetName").appendChild(new Option(name, name, false, name === profile.sheet_name)));
      const notes = profile.warnings || [];
      $("uploadNotes").hidden = notes.length === 0;
      $("uploadNotes").textContent = notes.join(" ");
      $("profileSummary").innerHTML = [
        metric("행", profile.row_count),
        metric("컬럼", profile.column_count),
        metric("헤더 행", Number(profile.header_row_index) + 1),
        metric("자유응답 후보", profile.recommended_text_columns.length)
      ].join("");
      const textSelect = $("textColumn");
      textSelect.innerHTML = "";
      // 추천이 틀릴 수 있으므로 추천 열을 위에 두고 나머지 열도 모두 고를 수 있게 한다.
      const recommendedNames = new Set(profile.recommended_text_columns.map((column) => column.column_name));
      [...profile.recommended_text_columns, ...profile.columns.filter((column) => !recommendedNames.has(column.column_name))]
        .forEach((column) => textSelect.appendChild(new Option(recommendedNames.has(column.column_name) ? `${column.column_name} (추천)` : column.column_name, column.column_name)));
      textSelect.disabled = false;
      const groupSelect = $("groupColumns");
      groupSelect.innerHTML = "";
      profile.columns
        .filter((column) => column.detected_type === "Categorical Metadata")
        .slice(0, 12)
        .forEach((column) => {
          const option = new Option(column.column_name, column.column_name);
          option.selected = groupSelect.options.length < 3;
          groupSelect.appendChild(option);
        });
      groupSelect.disabled = groupSelect.options.length === 0;
      const rows = profile.columns.map((column) => `
        <tr>
          <td>${escapeHtml(column.column_name)}</td>
          <td>${escapeHtml(columnTypeLabel(column.detected_type))}</td>
          <td>${column.confidence}</td>
          <td>${column.text_score}</td>
          <td>${pct(column.missing_rate)}</td>
          <td>${escapeHtml((column.reasons || []).join(" "))}</td>
        </tr>
      `).join("");
      $("profileTable").className = "table-wrap";
      $("profileTable").innerHTML = `
        <table>
          <thead><tr><th>컬럼</th><th>종류</th><th>판단 확신도</th><th>자유응답 점수</th><th>빈칸 비율</th><th>근거</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      `;
    }

    function columnTypeLabel(type) {
      return {
        "Free-text Response": "자유응답",
        "Free-text Candidate": "자유응답일 수 있음",
        "Categorical Metadata": "그룹(부서·직급 등)",
        "Identifier": "번호·식별자",
        "Timestamp": "날짜·시각",
        "Scale": "척도 점수",
        "Noise/Empty": "빈 열",
      }[type] || type;
    }

    function reviewStatusLabel(status) {
      return {
        not_reviewed: "아직 검토하지 않음",
        approved: "검토 완료",
        reviewed: "검토 완료",
        changes_pending_review: "검토 뒤 고쳐서 다시 검토 필요",
        changes_requested: "수정 필요",
      }[status] || status;
    }

    async function recordHumanReview() {
      if (!state.runId) return;
      const reviewer = window.prompt("검토자 이름 또는 내부 식별자를 입력하세요.", "");
      if (!reviewer || !reviewer.trim()) return;
      const notes = window.prompt("검토 메모를 입력하세요. 자동 라벨·대표 응답·개인정보를 확인했는지 기록하세요.", "") || "";
      const confirmed = window.confirm("현재 토픽 수, 토픽 이름, 대표 응답과 개인정보 표시를 검토 완료로 기록할까요?");
      if (!confirmed) return;
      setBusy("reviewBtn", true);
      try {
        const res = await fetch(`/model-runs/${encodeURIComponent(state.runId)}/edits`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            edit_type: "record_review",
            user_id: reviewer.trim(),
            payload: { decision: "approved", notes }
          })
        });
        const payload = await readJson(res);
        const review = payload.human_review || {};
        setStatus("reviewStatus", `검토 기록 완료: ${review.reviewer || reviewer.trim()}`, "ok");
      } catch (err) {
        setStatus("reviewStatus", `검토 기록 실패: ${err.message}`, "error");
      } finally {
        setBusy("reviewBtn", false);
      }
    }

    function activateTab(tabName) {
      document.querySelectorAll(".tab").forEach((item) => item.classList.toggle("active", item.dataset.tab === tabName));
      document.querySelectorAll(".tab-panel").forEach((item) => item.classList.toggle("active", item.id === tabName));
      if (tabName === "history" && !state.historyLoaded) loadRecentProjects();
    }

    function updateProviderSettings() {
      const provider = $("llmProvider").value;
      $("externalTransferConfirmed").checked = false;
      $("providerSettings").style.display = provider ? "grid" : "none";
      $("baseUrlField").style.display = provider === "azure_openai" || provider === "custom" ? "block" : "none";
      $("azureVersionField").style.display = provider === "azure_openai" ? "block" : "none";
      $("embeddingModelField").style.display = provider === "claude" ? "none" : "block";
      populateModelOptions(provider);
      if (provider === "openai") {
        $("llmModel").placeholder = "gpt-5.5";
        $("embeddingModel").placeholder = "text-embedding-3-small";
      } else if (provider === "gemini") {
        $("llmModel").placeholder = "gemini-3.5-flash";
        $("embeddingModel").placeholder = "gemini-embedding-001";
      } else if (provider === "claude") {
        $("llmModel").placeholder = "claude-sonnet-5";
      } else if (provider === "azure_openai") {
        $("llmModel").placeholder = "Azure chat deployment name";
        $("embeddingModel").placeholder = "Azure embedding deployment name";
      } else if (provider === "custom") {
        $("llmModel").placeholder = "OpenAI-compatible chat model";
        $("embeddingModel").placeholder = "OpenAI-compatible embedding model";
      }
    }

    function populateModelOptions(provider) {
      const options = MODEL_OPTIONS[provider] || [];
      $("modelSelectField").style.display = options.length ? "block" : "none";
      $("llmModelSelect").innerHTML = "";
      options.forEach(([value, label]) => {
        $("llmModelSelect").appendChild(new Option(label, value));
      });
      if (options.length) {
        $("llmModelSelect").appendChild(new Option("직접 입력", "__custom"));
        $("llmModelSelect").value = options[0][0];
      }
      syncModelSelection();
    }

    function syncModelSelection() {
      const provider = $("llmProvider").value;
      const hasPreset = Boolean(MODEL_OPTIONS[provider]);
      const useCustom = !hasPreset || $("llmModelSelect").value === "__custom";
      $("llmModelCustomField").style.display = provider && useCustom ? "block" : "none";
      if (hasPreset && !useCustom) $("llmModel").value = "";
    }

    function selectedChatModel() {
      const provider = $("llmProvider").value;
      if (MODEL_OPTIONS[provider] && $("llmModelSelect").value !== "__custom") {
        return $("llmModelSelect").value || null;
      }
      return $("llmModel").value || null;
    }

    function renderRecommendation(rec) {
      const wider = rec.wider ? `${rec.wider.topic_count}개` : "-";
      const detailed = rec.detailed ? `${rec.detailed.topic_count}개` : "-";
      $("recommendationSummary").innerHTML = [
        metric("모드", rec.mode),
        metric(rec.sentiment_summary?.analysis_unit === "context_segment" ? "유효 맥락 구간" : "유효 응답", rec.valid_response_count),
        metric(rec.recommended.params?.diagnostics_status === "invalidated_by_user_edit" ? "현재 토픽 수" : rec.recommended.params?.selected_by_user ? "고른 토픽 수" : "권장 토픽 수", `${rec.recommended.topic_count}개`),
        metric("대안", `${wider} / ${detailed}`)
      ].join("");
      renderRecommendationExplanation(rec);
      const rows = (rec.candidates || []).map((candidate) => `
        <tr>
          <td>${candidate.rank}</td>
          <td>${candidate.topic_count}</td>
          <td>${diagnosticValue(candidate, candidate.score)}</td>
          <td>${escapeHtml(candidate.params.engine)}</td>
          <td>${candidate.params.quality_gate_passed === true ? "통과" : (candidate.params.quality_gate_passed === false ? `보류: ${escapeHtml((candidate.params.quality_gate_reasons || []).join(" · "))}` : "이전 결과")}</td>
          <td>${diagnosticValue(candidate, candidate.metrics.stability)}</td>
          <td>${diagnosticValue(candidate, candidate.metrics.coherence)}</td>
          <td>${diagnosticValue(candidate, candidate.metrics.semantic_quality)}</td>
          <td>${diagnosticValue(candidate, candidate.metrics.coverage)}</td>
          <td>${diagnosticValue(candidate, candidate.metrics.weight_acceptability)}</td>
        </tr>
      `).join("");
      const warnings = [...new Set([...(rec.warnings || []), ...(rec.quality_warnings || [])])]
        .map((warning) => `<span class="pill warn">${escapeHtml(warning)}</span>`)
        .join(" ");
      $("candidateTable").className = "stack";
      $("candidateTable").innerHTML = `
        <details class="detail-panel">
          <summary>전문가용 세부 근거 보기</summary>
          <div class="row">${warnings}</div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>기본 점수 순위</th><th>토픽 수</th><th>복합 평가</th><th>엔진</th><th>구조 관문</th><th>군집 품질 종합점수</th><th>토픽 해석 가능성 점수</th><th>군집 분리도</th><th>분석 포함률</th><th>가중치 시나리오 선정률</th></tr></thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </details>
      `;
    }

    function diagnosticValue(candidate, value) {
      return candidate.params?.diagnostics_status === "invalidated_by_user_edit" ? "편집 후 미평가" : escapeHtml(value ?? "—");
    }

    function renderRecommendationExplanation(rec) {
      const recommended = rec.recommended || {};
      const topicCount = recommended.topic_count || 0;
      const summary = firstValue(rec, ["plain_language_summary", "summary_plain_language"], firstValue(recommended, ["plain_language_summary", "summary_plain_language"], ""));
      const reason = firstValue(rec, ["topic_count_explanation", "recommendation_reason", "topic_count_reason", "why_recommended"], firstValue(recommended, ["recommendation_reason", "topic_count_reason", "why_recommended"], ""));
      const warnings = [...new Set([...(rec.warnings || []), ...(rec.quality_warnings || [])])].filter(Boolean);
      const topics = recommended.topics || [];
      const invalidated = recommended.params?.diagnostics_status === "invalidated_by_user_edit";
      const metrics = invalidated ? {} : (recommended.metrics || {});
      const analysisUnit = rec.sentiment_summary?.analysis_unit === "context_segment" ? "맥락 구간" : "응답";
      const engine = engineLabel((recommended.params || {}).engine || "unknown");
      const reviewRequired = (recommended.params || {}).result_quality_status === "review_required";
      const chosen = !invalidated && recommended.params?.selected_by_user;
      const recommendationLabel = invalidated ? "사용자 편집안 · 미평가" : chosen ? "담당자가 고른 안" : reviewRequired ? "품질 검토 필요 후보" : "권장안";
      const priorityTopics = [...topics]
        .sort((a, b) => priorityScore(b) - priorityScore(a));
      $("recommendationExplanation").innerHTML = `
        <div class="dashboard">
          <section class="hero-insight">
            <div>
              <p class="eyebrow">담당자가 먼저 볼 결론</p>
              <div class="hero-number"><strong>${escapeHtml(topicCount)}</strong><span>개 토픽</span></div>
              <div class="meta-line">
                <span class="pill">유효 ${analysisUnit} ${escapeHtml(rec.valid_response_count)}건</span>
                <span class="pill">${escapeHtml(engine)}</span>
                <span class="pill">권장 범위 ${escapeHtml((rec.allowed_topic_range || []).join("-"))}개</span>
                ${reviewRequired ? `<span class="pill warn">확정 사용 금지 · 재검토 필요</span>` : ""}
              </div>
            </div>
            <div>
              <p class="eyebrow">한 줄 해석</p>
              <p class="hero-copy">${escapeHtml(summary || `${topicCount}개로 나누면 담당자가 읽고 대응하기 가장 무난합니다.`)}</p>
            </div>
          </section>

          <section class="decision-grid">
            ${decisionCard("wide", "더 적게 묶으면", rec.wider ? `${rec.wider.topic_count}개 대안` : "대안 없음", "서로 다른 의견이 한 바구니에 섞일 수 있어 담당 부서와 조치 방향을 나누기 어렵습니다.", rec.wider)}
            ${decisionCard("recommended", recommendationLabel, `${topicCount}개`, invalidated ? "사용자가 토픽 구성을 변경했습니다. 편집 후 품질은 다시 평가되지 않았으므로 대표 응답과 분포를 검토하세요." : reviewRequired ? "자동 품질 기준을 충족하지 못했습니다. 대표 응답과 다른 후보를 비교하기 전에는 확정값으로 사용하지 마세요." : "응답끼리는 비슷하게 묶이고 토픽끼리는 비교적 구분되어 담당자가 이름을 붙이고 읽기 쉬운 균형점입니다.")}
            ${decisionCard("detailed", "더 잘게 나누면", rec.detailed ? `${rec.detailed.topic_count}개 대안` : "대안 없음", "세부 차이는 더 보이지만 비슷한 이야기가 쪼개져 전체 흐름을 파악하기 어려울 수 있습니다.", rec.detailed)}
          </section>

          ${sentimentOverview(rec)}

          <section class="dashboard-section">
            <p class="eyebrow">토픽 수를 정한 이유</p>
            <h3>${invalidated ? "사용자 편집 후 품질 점수는 다시 평가되지 않았습니다" : "구조 관문·복합 평가·가중치 민감도·재표본 진단을 함께 봤습니다"}</h3>
            <p>${escapeHtml(reason)}</p>
            <details><summary>점수 자세히 보기(분석을 아는 사람이 확인할 때)</summary>
            <div class="score-grid">
              ${scoreCard("군집 품질 종합점수", metrics.stability, "분리도·키워드 동시출현·크기 균형을 결합한 휴리스틱이며 통계적 안정성이 아닙니다")}
              ${scoreCard("토픽 해석 가능성 점수", metrics.coherence, "UMass 방식의 휴리스틱입니다. 드문 단어는 평활 때문에 높게 나올 수 있어 보정 진단과 함께 읽으세요")}
              ${metrics.coherence_smoothed !== undefined ? scoreCard("희귀어 평활 보정 진단", metrics.coherence_smoothed, "단어쌍 동시출현에 0.5, 기준 단어 빈도에 1을 더한 보조 진단입니다. 복합 선정 점수에는 포함되지 않습니다") : ""}
              ${scoreCard("군집 분리도", metrics.semantic_quality, "노이즈 응답을 제외한 cosine silhouette의 음수를 0으로 제한한 값")}
              ${scoreCard("분석 포함률", metrics.coverage, "노이즈로 제외되지 않고 토픽에 배정된 유효 응답 비율")}
              ${scoreCard("토픽 키워드 다양성", metrics.diversity, "단어·구 포함 중복을 줄인 뒤 토픽별 상위 키워드가 서로 겹치지 않는 정도")}
              ${scoreCard("라벨 해석 가능성", metrics.labelability, "대표 응답의 충실도와 소속 문서가 상위 키워드로 설명되는 비율을 결합한 값")}
              ${metrics.keyword_document_support !== undefined ? scoreCard("키워드 응답 설명률", metrics.keyword_document_support, "각 토픽의 상위 키워드가 2개 이상 나타나는 소속 응답 비율의 평균") : ""}
              ${scoreCard("토픽 크기 균형", metrics.balance, "한 토픽의 과도한 지배 여부를 엔트로피 기반으로 점검한 값")}
              ${metrics.weight_acceptability !== undefined ? scoreCard("가중치 시나리오 선정률", metrics.weight_acceptability, "기본 가중치를 각각 50~150% 범위에서 바꾸고 재정규화한 512개 시나리오 중 같은 후보가 선택된 비율입니다. 정확도 확률이 아닙니다") : ""}
              ${metrics.bootstrap_gate_pass_rate !== undefined ? scoreCard("Bootstrap 구조 관문 통과율", metrics.bootstrap_gate_pass_rate, "현재 토픽 배정에 조건부로 응답을 500회 복원추출했을 때 최소 크기와 포함률 관문을 유지한 비율입니다. 통계적 검정력이 아닙니다") : ""}
              ${metrics.resampling_stability !== undefined ? scoreCard("부분표본 일치도", metrics.resampling_stability, "선정 후보를 80% 층화 부분표본으로 5회 다시 적합한 ARI 평균이며 권장 점수에는 포함되지 않습니다") : ""}
            </div></details>
          </section>

          <section class="dashboard-section">
            <p class="eyebrow">우선 확인할 토픽</p>
            <h3>응답이 많고 급하다는 표현이 많은 토픽부터</h3>
            <div class="priority-list">
              ${priorityTopics.length ? priorityTopics.map(priorityCard).join("") : `<div class="empty">표시할 토픽이 없습니다.</div>`}
            </div>
          </section>

          <section class="dashboard-section">
            <p class="eyebrow">전체 토픽 표</p>
            <h3>${invalidated ? "고친 뒤의 모든 토픽" : chosen ? "고른 안의 모든 토픽" : reviewRequired ? "검토 필요 후보의 모든 토픽" : "권장안의 모든 토픽"}</h3>
            <p>위 카드의 토픽을 건수와 감정만 모아 견줍니다.</p>
            ${topicTable(topics)}
          </section>

          ${warnings.length ? `
            <section class="dashboard-section">
              <p class="eyebrow">읽을 때 주의할 점</p>
              <div class="meta-line">${warnings.map((warning) => `<span class="pill warn">${escapeHtml(warning)}</span>`).join("")}</div>
            </section>
          ` : ""}
        </div>
      `;
    }

    function decisionCard(kind, label, value, text, candidate = null) {
      return `
        <article class="decision-card ${kind}">
          <p class="eyebrow">${escapeHtml(label)}</p>
          <h3>${escapeHtml(value)}</h3>
          <p>${escapeHtml(text)}</p>
          ${candidate ? `<button class="secondary" type="button" data-candidate="${escapeAttr(candidate.candidate_id)}">이 대안으로 바꾸기</button>` : ""}
        </article>
      `;
    }

    function sentimentOverview(rec) {
      const summary = rec.sentiment_summary || {};
      const count = Number(summary.analyzed_count || 0);
      if (!count) return "";
      const diagnostics = rec.analysis_diagnostics || {};
      const lexicon = summary.lexicon || {};
      const isChat = summary.analysis_unit === "context_segment";
      return `<section class="dashboard-section"><p class="eyebrow">전체 응답의 감정 분포</p>
        <h3>토픽 분석과 함께 ${count}개 ${isChat ? "맥락 구간" : "응답"}의 감정을 분석했습니다</h3>
        ${isChat ? `<p>원문 메시지 ${Number(summary.source_message_count || 0)}개를 묶은 구간 기준입니다. 사람 수나 개별 메시지 수가 아니며, 혼합 감정에는 여러 발화자의 의견이 포함될 수 있습니다.</p>` : ""}
        ${sentimentCounts(summary.label_counts || {}, count, summary.no_evidence_count)}
        <p>'판단 못함'은 감정 낱말이 없어 긍정·부정을 가르지 못한 응답이며, 불만이 없다는 뜻이 아닙니다. 감정 낱말이 있는 응답은 ${pct(summary.evidence_coverage)}입니다.</p>
        ${summary.needs_review_count !== undefined ? `<p>문맥 검토 필요 ${Number(summary.context_review_count ?? summary.needs_review_count)}건. ${summary.context_review_count === undefined ? "이전 결과라 감정 낱말이 없는 응답도 들어 있습니다." : "인용·가정처럼 원문을 다시 볼 응답이며,"} 까닭은 '분석 결과' 탭의 응답별 근거에 있습니다.</p>` : ""}
        <details><summary>전처리·감정사전 확인</summary><p>${escapeHtml(diagnostics.tokenizer || "")} · 내장 감정사전 ${Number(lexicon.entry_count || 0)}항목 · v${escapeHtml(lexicon.version || "")}</p>
        <p>규칙 버전 ${escapeHtml(lexicon.rules_version || "이전 버전")} · 무응답 ${Number(diagnostics.no_opinion_count || 0)}건 · 주제 단어 없음 ${Number(diagnostics.empty_topic_vocabulary_count || 0)}건 · 동일 문장 반복 ${Number(diagnostics.duplicate_response_count || 0)}건</p></details></section>`;
    }

    // 감정 낱말이 없는 응답을 중립으로 보이면 불만이 없다는 뜻으로 읽힌다. 나눠 세지 않은 옛 결과는 합쳐 적는다.
    function sentimentCounts(counts, total, unknown) {
      const split = unknown !== undefined && unknown !== null;
      const rows = [["positive", "긍정", counts.positive], ["neutral", split ? "중립" : "중립·판단 못함", (counts.neutral || 0) - (split ? unknown : 0)],
        ...(split ? [["neutral", "판단 못함", unknown]] : []), ["negative", "부정", counts.negative], ["mixed", "긍정/부정 혼재", counts.mixed]];
      return `<div class="sentiment-bars" aria-label="감정별 응답 수">${rows.map(([label, name, value]) => {
        const count = Math.max(0, Number(value || 0));
        const width = Math.max(0, Math.min(100, count / Math.max(1, total) * 100));
        return `<div class="sentiment-meter"><span>${escapeHtml(name)}</span><div class="sentiment-meter-track" aria-hidden="true"><div class="sentiment-meter-fill ${label}" style="width:${width}%"></div></div><span>${count}건 · ${pct(width / 100)}</span></div>`;
      }).join("")}</div>`;
    }

    // 그룹 컬럼을 골랐을 때만 보인다. 워드의 '응답자 특성별 토픽'과 같은 표다.
    async function loadGroupTables() {
      const version = ++groupRequestVersion;
      $("groupSection").hidden = true;
      if (!state.runId) return;
      try {
        const { tables, note } = await readJson(await fetch(`/model-runs/${encodeURIComponent(state.runId)}/groups`));
        if (version !== groupRequestVersion || !tables.length) return;
        $("groupNote").textContent = note;
        $("groupTables").innerHTML = tables.map((table) => `<h4>${escapeHtml(table.group_column)}</h4><div class="table-wrap"><table>
          <thead><tr><th>토픽</th>${table.groups.map((group) => `<th>${escapeHtml(group)}</th>`).join("")}<th>합계</th></tr></thead>
          <tbody>${table.topics.map((topic) => `<tr><td>${escapeHtml(topic.topic_id)} ${escapeHtml(topic.label)}</td>${topic.cells.map((cell) => `<td>${groupCell(cell)}</td>`).join("")}<td>${Number(topic.count)}</td></tr>`).join("")}</tbody></table></div>`).join("");
        $("groupSection").hidden = false;
      } catch (error) {
        if (version !== groupRequestVersion) return;
        $("groupNote").textContent = "집단별 표를 불러오지 못했습니다. 같은 표가 워드와 엑셀 보고서에 있습니다.";
        $("groupTables").innerHTML = "";
        $("groupSection").hidden = false;
      }
    }

    function groupCell(cell) {
      if (cell.hidden) return "<small>숨김</small>";
      const share = cell.share === null ? "" : ` (${Math.round(cell.share * 100)}%)`;
      const complaint = cell.negative_band === "절반 이상" ? "<br><small>부정 절반 이상</small>" : "";
      return `${Number(cell.count)}${share}${complaint}`;
    }

    async function loadDocuments(offset = 0) {
      if (!state.runId) return;
      const version = ++documentRequestVersion;
      const runId = state.runId;
      const params = new URLSearchParams({offset: String(offset), limit: "25"});
      if ($("documentTopic").value) params.set("topic_id", $("documentTopic").value);
      if ($("documentSentiment").value) params.set("sentiment_label", $("documentSentiment").value);
      $("documentRows").textContent = "응답을 불러오는 중입니다.";
      try {
        const payload = await readJson(await fetch(`/model-runs/${encodeURIComponent(runId)}/documents?${params}`));
        if (version !== documentRequestVersion || runId !== state.runId) return;
        documentOffset = offset;
        $("documentRows").className = "table-wrap";
        $("documentRows").innerHTML = payload.items.length ? `<table><thead><tr><th>행·토픽</th><th>응답·형태소</th><th>감정과 근거</th><th>모델 소속도</th></tr></thead><tbody>${payload.items.map(item => {
          const sentiment = item.sentiment || {};
          const assignment = item.assignment || {};
          const evidence = (sentiment.evidence_spans || []).map(e => `${e.text}${e.negated ? " (부정 표현 반영)" : ""}`).join(" · ");
          const sentimentName = item.is_no_opinion ? "무응답 제외" : sentiment.evidence_status === "no_match" ? "판단 못함" : sentiment.polarity_label ? sentimentLabel(sentiment.polarity_label) : "미분석";
          const reviewReasons = (sentiment.review_reasons || []).map(sentimentReviewReason).join(" · ");
          const doubtful = sentiment.needs_review && (sentiment.review_reasons || []).join() !== "no_dictionary_evidence";
          const sourceRows = item.source_row_indices || [];
          const source = payload.analysis_unit === "context_segment" ? `구간 ${Number(item.row_index)}<br><small>${sourceRows.length ? `원본 행 ${escapeHtml(sourceRows.join(", "))}` : "이전 결과: 원본 행 미기록"}</small>` : `${Number(item.row_index)}번째 응답${item.source_row ? `<br><small>원본 파일 ${Number(item.source_row)}행</small>` : ""}`;
          const place = item.is_no_opinion ? "무응답" : assignment.topic_id === "OUTLIER" ? "미분류" : assignment.topic_id || "뺀 토픽";
          const pick = item.is_no_opinion ? "" : `<label><input type="checkbox" data-document="${escapeAttr(item.document_id)}" aria-label="${escapeAttr(item.row_index)}번째 응답 고르기"> 고르기</label>`;
          return `<tr><td>${pick}${source}<br>${escapeHtml(place)}</td><td>${escapeHtml(item.redacted_text)}<br><small>${escapeHtml((item.topic_tokens || []).join(" · "))}</small></td><td>${escapeHtml(sentimentName)}${doubtful ? " · 감정 검토 필요" : ""}<br>${escapeHtml(evidence)}${reviewReasons ? `<br><small>${escapeHtml(reviewReasons)}</small>` : ""}</td><td>${assignment.probability !== undefined ? Number(assignment.probability).toFixed(2) : "—"}${assignment.needs_review ? " · 토픽 검토 필요" : ""}</td></tr>`;
        }).join("")}</tbody></table>` : `<p class="empty">선택한 조건에 해당하는 응답이 없습니다.</p>`;
        $("moveTools").hidden = !payload.items.some((item) => !item.is_no_opinion);
        $("moveBtn").disabled = true;
        $("documentPage").textContent = `${payload.total ? offset + 1 : 0}–${Math.min(payload.total, offset + 25)} / ${payload.total}건 · 소속도는 정확도 확률이 아닙니다.`;
        $("documentPrev").disabled = offset === 0;
        $("documentNext").disabled = offset + 25 >= payload.total;
      } catch (error) {
        if (version === documentRequestVersion) $("documentRows").textContent = "응답을 불러오지 못했습니다. 다시 시도해 주세요.";
      }
    }

    function pickedDocuments() {
      return [...$("documentRows").querySelectorAll("input[data-document]:checked")].map((box) => box.dataset.document);
    }

    async function moveResponses() {
      const payload = { document_ids: pickedDocuments() };
      const target = $("moveTarget").value;
      if (!payload.document_ids.length) return;
      if (target === "NEW") {
        const label = window.prompt("새 토픽의 이름을 적어 주세요.");
        if (!label || !label.trim()) return;
        payload.new_label = label.trim();
      } else payload.topic_id = target;
      const topic = $("documentTopic").value;
      const offset = documentOffset;
      setStatus("moveStatus", "옮기는 중", "");
      const moved = await editTopics("move_responses", payload, `응답 ${payload.document_ids.length}건을 옮겼습니다.`);
      if (moved === undefined) return;
      setStatus("moveStatus", $("topicEditStatus").textContent, moved ? "ok" : "error");
      if (!moved) return;
      // 보던 자리로 돌아가 이어서 고칠 수 있게 한다.
      if ([...$("documentTopic").options].some((option) => option.value === topic)) $("documentTopic").value = topic;
      await loadDocuments(offset);
      if (offset && !$("documentRows").querySelector("tr")) await loadDocuments(offset - 25);
    }

    function sentimentReviewReason(code) {
      return REVIEW_REASONS[code] || code;
    }

    function scoreCard(label, value, description) {
      if (value === undefined || value === null) return `<article class="score-card"><div class="score-head"><span>${escapeHtml(label)}</span><span>미평가</span></div><p>${escapeHtml(description)}</p></article>`;
      const score = Math.max(0, Math.min(1, Number(value) || 0));
      return `
        <article class="score-card">
          <div class="score-head"><span>${escapeHtml(label)}</span><span>${score.toFixed(2)}</span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.round(score * 100)}%"></div></div>
          <p>${escapeHtml(description)}</p>
        </article>
      `;
    }

    function priorityCard(topic) {
      const tone = sentimentTone(topic.sentiment_label);
      const rep = (topic.representative_responses || [])[0] || "";
      return `
        <article class="priority-item ${tone}">
          <div class="priority-body">
            <div class="priority-head">
              <h4>${escapeHtml(topic.topic_id)} ${escapeHtml(topic.label)}</h4>
              <div class="meta-line">
                <span class="pill">${escapeHtml(topic.count)}건 · ${pct(topic.share)}</span>
                <span class="pill ${tone === "negative" ? "warn" : ""}">${escapeHtml(topicSentimentLabel(topic))} · 처리 우선도 ${Number(topic.urgency_score || 0).toFixed(2)}</span>
              </div>
            </div>
            <p>${escapeHtml(topic.plain_language_summary || topic.summary || "")}</p>
            ${sentimentDetail(topic)}
            ${topic.suggested_action ? `<p><strong>다음 행동:</strong> ${escapeHtml(topic.suggested_action)}</p>` : ""}
            ${rep ? `<p><strong>대표 의견:</strong> ${escapeHtml(shorten(rep, 120))}</p>` : ""}
          </div>
        </article>
      `;
    }

    function sentimentDetail(topic, compact = false) {
      const counts = topic.sentiment_distribution || {};
      if (compact && Object.keys(counts).length) return `<div class="sentiment-detail">${sentimentCounts(counts, topic.count, topic.sentiment_unknown_count)}</div>`;
      const tone = sentimentTone(topic.sentiment_label);
      const score = Number(topic.sentiment_score || 0);
      const urgency = Math.max(0, Math.min(1, Number(topic.urgency_score || 0)));
      const strength = Math.round(Math.abs(score) * 100);
      const urgencyWidth = Math.round(urgency * 100);
      const evidence = (topic.sentiment_evidence || []).slice(0, compact ? 4 : 6);
      const plain = topic.sentiment_plain_language || sentimentFallback(topic);
      const scoreText = score > 0.05 ? `긍정 어휘 신호 ${score.toFixed(2)}` : score < -0.05 ? `부정 어휘 신호 ${score.toFixed(2)}` : `어느 쪽도 뚜렷하지 않음 ${score.toFixed(2)}`;
      return `
        <div class="sentiment-detail">
          <div class="meta-line">
            <span class="pill ${tone === "negative" ? "warn" : ""}">${escapeHtml(topicSentimentLabel(topic))}</span>
            <span class="pill">${escapeHtml(sentimentMethodLabel(topic.sentiment_method))}</span>
          </div>
          <p>${escapeHtml(plain)}</p>
          ${topic.sentiment_distribution && Object.keys(topic.sentiment_distribution).length ? `<p>응답별 사전 분석 분포</p>${sentimentCounts(topic.sentiment_distribution, topic.count, topic.sentiment_unknown_count)}` : ""}
          <div class="sentiment-bars">
            <div class="sentiment-meter">
              <span>어휘 극성 신호</span>
              <div class="sentiment-meter-track"><div class="sentiment-meter-fill ${tone}" style="width:${strength}%"></div></div>
              <span>${escapeHtml(scoreText)}</span>
            </div>
            <div class="sentiment-meter">
              <span>처리 우선도</span>
              <div class="sentiment-meter-track"><div class="sentiment-meter-fill ${urgency >= 0.5 ? "negative" : tone}" style="width:${urgencyWidth}%"></div></div>
              <span>${urgency.toFixed(2)}</span>
            </div>
          </div>
          ${evidence.length ? `<div class="sentiment-evidence">${evidence.map((item) => `<span class="pill">${escapeHtml(item)}</span>`).join("")}</div>` : ""}
        </div>
      `;
    }

    function topicTable(topics) {
      if (!topics.length) return `<div class="empty">표시할 토픽이 없습니다.</div>`;
      const rows = topics.map((topic) => {
        const tone = sentimentTone(topic.sentiment_label);
        const rep = (topic.representative_responses || [])[0] || "";
        const keywords = (topic.keywords || []).slice(0, 5).join(", ");
        return `
          <tr>
            <td class="topic-name">
              ${escapeHtml(topic.topic_id)} ${escapeHtml(topic.label)}
              <div class="meta-line">
                <span class="pill">${escapeHtml(topic.count)}건 · ${pct(topic.share)}</span>
                <span class="pill ${tone === "negative" ? "warn" : ""}">${escapeHtml(topicSentimentLabel(topic))}</span>
              </div>
            </td>
            <td class="topic-keywords">${escapeHtml(keywords || "-")}</td>
            <td class="topic-sentiment">${sentimentDetail(topic, true)}</td>
            <td class="topic-evidence">${rep ? escapeHtml(shorten(rep, 140)) : "-"}</td>
          </tr>
        `;
      }).join("");
      return `
        <div class="topic-table-wrap">
          <table class="topic-table">
            <thead>
              <tr>
                <th>분야</th>
                <th>주요 단어</th>
                <th>감정 신호 상세</th>
                <th>대표 의견</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      `;
    }

    function priorityScore(topic) {
      return (Number(topic.urgency_score || 0) * 0.55) + (Number(topic.share || 0) * 0.45);
    }

    function sentimentFallback(topic) {
      const label = topicSentimentLabel(topic);
      const evidence = (topic.sentiment_evidence || []).slice(0, 3).join(", ");
      const suffix = evidence ? ` 근거 표현은 ${evidence}입니다.` : " 뚜렷한 근거 표현은 많지 않습니다.";
      return `감정 방향은 '${label}'이고 처리 우선도는 ${Number(topic.urgency_score || 0).toFixed(2)}입니다.${suffix}`;
    }

    function sentimentMethodLabel(method) {
      const value = String(method || "").toLowerCase();
      if (value.includes("openai")) return "OpenAI 근거 보강";
      if (value.includes("gemini")) return "Gemini 근거 보강";
      if (value.includes("claude")) return "Claude 근거 보강";
      if (value.includes("morph_lexicon")) return "형태소·감정사전·부정문 규칙";
      if (value.includes("surface_lexicon")) return "대체 어휘 분석 · 검토 필요";
      if (value.includes("rule")) return "규칙·어휘 기반 신호";
      return value || "분석 방식 미상";
    }

    function sentimentTone(label) {
      const value = String(label || "neutral").toLowerCase();
      return ["positive", "negative", "mixed"].includes(value) ? value : "neutral";
    }

    // 중립이 가장 많은 토픽은 대개 감정 낱말이 없는 응답이 많은 것이라 '중립'으로 적지 않는다.
    function topicSentimentLabel(topic) {
      const tone = sentimentTone(topic.sentiment_label);
      return tone === "neutral" ? "감정 뚜렷하지 않음" : sentimentLabel(tone);
    }

    function sentimentLabel(label) {
      return {
        positive: "긍정",
        negative: "부정",
        mixed: "긍정/부정 혼재",
        neutral: "중립",
      }[String(label || "neutral").toLowerCase()] || "중립";
    }

    function engineLabel(engine) {
      return {
        dbscan_lsa_natural: "자연 군집 탐색",
        kmeans: "KMeans 군집",
        agglomerative: "계층 군집",
        nmf: "NMF 토픽모델",
        nmf_minibatch: "대용량 MiniBatch NMF 토픽모델",
        nmf_kl: "KL-NMF 토픽모델",
        lda: "LDA 토픽모델",
        bertopic: "BERTopic UMAP·HDBSCAN",
        local_embedding_kmeans: "로컬 E5 의미 임베딩",
        local_embedding_agglomerative: "로컬 E5 의미 임베딩",
        local_embedding_dbscan: "로컬 E5 의미 임베딩",
        openai_embedding_kmeans: "OpenAI 의미 임베딩",
        openai_embedding_agglomerative: "OpenAI 의미 임베딩",
        openai_embedding_dbscan: "OpenAI 의미 임베딩",
        gemini_embedding_kmeans: "Gemini 의미 임베딩",
        gemini_embedding_agglomerative: "Gemini 의미 임베딩",
        gemini_embedding_dbscan: "Gemini 의미 임베딩",
        azure_openai_embedding_kmeans: "Azure OpenAI 의미 임베딩",
        azure_openai_embedding_agglomerative: "Azure OpenAI 의미 임베딩",
        azure_openai_embedding_dbscan: "Azure OpenAI 의미 임베딩",
      }[String(engine || "")] || String(engine || "모델 비교");
    }

    function renderTopics(topics) {
      loadGroupTables();
      documentRequestVersion++;
      documentOffset = 0;
      $("documentRows").className = "empty";
      $("documentRows").textContent = "응답 확인을 눌러 세부 근거를 확인하세요.";
      $("documentPage").textContent = "";
      $("documentPrev").disabled = true;
      $("documentNext").disabled = true;
      $("moveTools").hidden = true;
      setStatus("moveStatus", "", "");
      $("moveTarget").innerHTML = `${topics.map(topic => `<option value="${escapeAttr(topic.topic_id)}">${escapeHtml(topic.topic_id)} ${escapeHtml(topic.label)}</option>`).join("")}<option value="NEW">새 토픽 만들기</option><option value="OUTLIER">미분류</option>`;
      $("documentTopic").innerHTML = `<option value="">전체</option>${topics.map(topic => `<option value="${escapeAttr(topic.topic_id)}">${escapeHtml(topic.label)}</option>`).join("")}<option value="OUTLIER">미분류</option>`;
      if (!topics.length) {
        $("topicList").className = "empty";
        $("topicList").textContent = "토픽 결과가 없습니다.";
        return;
      }
      $("topicList").className = "topic-grid";
      $("topicList").innerHTML = topics.map((topic) => `
        <article class="topic">
          <div class="row">
            <h3>${escapeHtml(topic.topic_id)} ${escapeHtml(topic.label)}</h3>
            <span class="pill">${topic.count}건 · ${pct(topic.share)}</span>
            <span class="pill ${topic.sentiment_label === "negative" ? "warn" : ""}">${escapeHtml(topicSentimentLabel(topic))} · 처리 우선도 ${Number(topic.urgency_score || 0).toFixed(2)}</span>
            <span class="pill">${escapeHtml(sentimentMethodLabel(topic.sentiment_method))}</span>
          </div>
          <p>${escapeHtml(topic.summary)}</p>
          ${topic.plain_language_summary ? `<h4>쉽게 읽는 해석</h4><p class="plain-note">${escapeHtml(topic.plain_language_summary)}</p>` : ""}
          ${topic.suggested_action ? `<h4>대응 방안</h4><p class="plain-note">${escapeHtml(topic.suggested_action)}</p>` : ""}
          ${topic.sentiment_plain_language ? `<h4>감정 해석</h4><p class="plain-note">${escapeHtml(topic.sentiment_plain_language)}</p>` : ""}
          <p>${escapeHtml((topic.keywords || []).join(", "))}</p>
          ${topic.sentiment_evidence && topic.sentiment_evidence.length ? `<p>감정 근거: ${escapeHtml(topic.sentiment_evidence.join(", "))}</p>` : ""}
          <ol class="reps">${(topic.representative_responses || []).map((rep) => `<li>${escapeHtml(rep)}</li>`).join("")}</ol>
          <div class="row">
            <button class="secondary" type="button" data-rename-topic="${escapeAttr(topic.topic_id)}">이름 바꾸기</button>
            <button class="secondary" type="button" data-merge-topic="${escapeAttr(topic.topic_id)}">다른 토픽과 합치기</button>
            <button class="secondary" type="button" data-exclude-topic="${escapeAttr(topic.topic_id)}">토픽 전체 빼기</button>
          </div>
        </article>
      `).join("");
    }

    async function editTopics(editType, payload, doneMessage) {
      if (!state.runId) return;
      const runId = state.runId;
      setStatus("topicEditStatus", "고치는 중", "");
      try {
        const result = await readJson(await fetch(`/model-runs/${encodeURIComponent(runId)}/edits`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ edit_type: editType, payload, user_id: "담당자" })
        }));
        if (runId !== state.runId) return;
        state.recommendation = result.recommendation;
        renderRecommendation(result.recommendation);
        renderTopics(result.topics || []);
        // 고치기 전 보고서를 이미 나눠 줬다면, 둘을 견줘 숨긴 소수 집단의 건수를 알아낼 수 있다.
        const replaced = $("downloadLinks").children.length ? " 앞서 나눠 준 보고서가 있으면 새것으로 바꿔 주세요. 둘을 견주면 숨긴 집단의 건수가 드러날 수 있습니다." : "";
        $("downloadLinks").innerHTML = "";
        const review = (result.human_review || {}).status;
        if (review === "changes_pending_review") setStatus("reviewStatus", "토픽을 고쳐 검토 기록이 풀렸습니다. 다시 검토를 기록하세요.", "");
        setStatus("topicEditStatus", `${doneMessage} 보고서는 다시 생성해야 바뀐 내용이 들어갑니다.${replaced}`, "ok");
        return true;
      } catch (err) {
        setStatus("topicEditStatus", `고치지 못했습니다. ${err.message}`, "error");
        return false;
      }
    }

    function currentTopics() {
      return state.recommendation?.recommended?.topics || [];
    }

    function renameTopic(topicId) {
      const topic = currentTopics().find((item) => item.topic_id === topicId);
      if (!topic) return;
      const label = window.prompt("새 토픽 이름을 입력하세요.", topic.label);
      if (!label || !label.trim() || label.trim() === topic.label) return;
      editTopics("rename_topic", { topic_id: topicId, label: label.trim() }, "토픽 이름을 바꿨습니다.");
    }

    function mergeTopic(topicId) {
      const topics = currentTopics();
      const topic = topics.find((item) => item.topic_id === topicId);
      const others = topics.filter((item) => item.topic_id !== topicId);
      if (!topic || !others.length) return setStatus("topicEditStatus", "합칠 다른 토픽이 없습니다.", "error");
      const answer = window.prompt(`'${topic.label}'와 합칠 토픽 번호를 입력하세요.\n${others.map((item) => `${item.topic_id} ${item.label} (${item.count}건)`).join("\n")}`, others[0].topic_id);
      if (!answer) return;
      const other = others.find((item) => item.topic_id.toLowerCase() === answer.trim().toLowerCase());
      if (!other) return setStatus("topicEditStatus", `${answer.trim()} 토픽이 없습니다. T01 같은 번호를 입력해 주세요.`, "error");
      const label = window.prompt("합친 토픽의 이름을 입력하세요.", `${topic.label}, ${other.label}`);
      if (!label || !label.trim()) return;
      editTopics("merge_topics", { source_topic_ids: [topicId, other.topic_id], target_label: label.trim() }, "두 토픽을 합쳤습니다.");
    }

    function excludeTopic(topicId) {
      const topic = currentTopics().find((item) => item.topic_id === topicId);
      if (!topic) return;
      if (!window.confirm(`'${topic.label}' ${topic.count}건을 결과에서 뺄까요? 뺀 응답은 미분류로 세고, 남은 토픽의 비율을 다시 계산합니다. 되돌리려면 다시 분석해야 합니다.`)) return;
      editTopics("exclude_topic", { topic_id: topicId }, "토픽을 결과에서 뺐습니다.");
    }

    function normalizeRecentProjects(payload) {
      const projects = Array.isArray(payload)
        ? payload
        : (payload.projects || payload.items || payload.recent || []);
      return Array.isArray(projects) ? projects : [];
    }

    function renderHistory(projects) {
      if (!projects.length) {
        setHistoryEmpty("최근 분석 이력이 없습니다.");
        return;
      }
      $("historyList").className = "history-list";
      $("historyList").innerHTML = projects.map((project) => {
        const record = project || {};
        const title = firstValue(record, ["project_name", "name", "title"], record.project?.name || "이름 없는 분석");
        const createdAt = firstValue(record, ["created_at", "createdAt", "updated_at"], null);
        const mode = firstValue(record, ["mode"], record.recommendation?.mode || null);
        const validCount = firstValue(record, ["valid_response_count"], record.recommendation?.valid_response_count || null);
        const topicCount = firstValue(record, ["topic_count", "recommended_topic_count"], record.recommendation?.recommended?.topic_count || null);
        const reviewStatus = firstValue(record, ["human_review_status"], "not_reviewed");
        const runId = firstValue(record, ["run_id", "id"], null);
        if (runId) state.reviewStatusByRun[runId] = reviewStatus;
        const datasetName = firstValue(record, ["dataset_name", "source_name", "filename"], null);
        const summary = firstValue(record, ["summary", "description"], "");
        const meta = [
          formatDate(createdAt),
          datasetName,
          mode ? `모드 ${mode}` : null,
          validCount !== null ? `유효 응답 ${validCount}건` : null,
          topicCount !== null ? `토픽 ${topicCount}개` : null,
          `검토: ${reviewStatusLabel(reviewStatus)}`,
          runId ? `Run ${runId}` : null
        ].filter(Boolean);
        return `
          <article class="history-item">
            <h3>${escapeHtml(title)}</h3>
            <div class="history-meta">${meta.map((item) => `<span>${escapeHtml(item)}</span>`).join("")}</div>
            ${summary ? `<p class="history-summary">${escapeHtml(summary)}</p>` : ""}
            <div class="history-actions">
              ${runId ? `<button class="primary" type="button" data-open-run="${escapeAttr(runId)}">결과 보기</button>` : ""}
              ${runId ? `<button class="secondary" type="button" data-delete-run="${escapeAttr(runId)}" data-delete-title="${escapeAttr(title)}">분석 결과 삭제</button>` : ""}
              ${record.dataset_id ? `<button class="danger" type="button" data-delete-dataset="${escapeAttr(record.dataset_id)}" data-delete-title="${escapeAttr(title)}">원본·연결 분석 삭제</button>` : ""}
            </div>
          </article>
        `;
      }).join("");
      document.querySelectorAll("[data-open-run]").forEach((button) => {
        button.addEventListener("click", () => openHistoricalRun(button.dataset.openRun));
      });
      document.querySelectorAll("[data-delete-run]").forEach((button) => {
        button.addEventListener("click", () => deleteRun(button.dataset.deleteRun, button.dataset.deleteTitle));
      });
      document.querySelectorAll("[data-delete-dataset]").forEach((button) => {
        button.addEventListener("click", () => deleteDatasetWithRuns(button.dataset.deleteDataset, button.dataset.deleteTitle));
      });
    }

    async function openHistoricalRun(runId) {
      if (!runId) return;
      const reviewStatus = state.reviewStatusByRun[runId] || "not_reviewed";
      setStatus("historyStatus", "결과를 불러오는 중", "");
      try {
        const recommendation = await readJson(
          await fetch(`/model-runs/${encodeURIComponent(runId)}/recommendation?compact=true`)
        );
        clearCurrentRun();
        state.runId = runId;
        state.recommendation = recommendation;
        renderRecommendation(recommendation);
        renderTopics(recommendation.recommended?.topics || []);
        setStatus("runStatus", "분석 이력에서 연 결과를 보고 있습니다.", "");
        setStatus("reviewStatus", `담당자 검토: ${reviewStatusLabel(reviewStatus)}`, reviewStatus === "approved" ? "ok" : "");
        $("excelBtn").disabled = false;
        $("wordBtn").disabled = false;
        $("powerpointBtn").disabled = false;
        $("reviewBtn").disabled = false;
        setStatus("historyStatus", "분석 결과를 불러왔습니다.", "ok");
        activateTab("recommendation");
      } catch (err) {
        setStatus("historyStatus", `결과를 불러오지 못했습니다. ${err.message}`, "error");
      }
    }

    async function deleteRun(runId, title) {
      if (!runId) return;
      const confirmed = window.confirm(`'${title || "이 분석"}'의 분석 결과와 서버에 만들어 둔 보고서 파일을 삭제할까요? 업로드 원본은 남습니다. 이 작업은 되돌릴 수 없습니다.`);
      if (!confirmed) return;
      try {
        await readJson(await fetch(`/model-runs/${encodeURIComponent(runId)}`, { method: "DELETE" }));
        if (state.runId === runId) clearCurrentRun();
        state.historyLoaded = false;
        await loadRecentProjects(true);
        setStatus("historyStatus", "분석 결과와 만들어 둔 보고서 파일을 삭제했습니다.", "ok");
      } catch (err) {
        setStatus("historyStatus", `삭제하지 못했습니다. ${err.message}`, "error");
      }
    }

    async function deleteDatasetWithRuns(datasetId, title) {
      if (!datasetId) return;
      const confirmed = window.confirm(`'${title || "이 프로젝트"}'의 업로드 원본, 연결된 모든 분석 결과와 서버에 만들어 둔 보고서 파일을 함께 삭제할까요? 내려받은 파일은 삭제되지 않으며 이 작업은 되돌릴 수 없습니다.`);
      if (!confirmed) return;
      try {
        await readJson(await fetch(`/datasets/${encodeURIComponent(datasetId)}?delete_runs=true`, { method: "DELETE" }));
        if (state.datasetId === datasetId) {
          state.datasetId = null;
          state.profile = null;
          clearCurrentRun();
          $("runBtn").disabled = true;
          setStatus("uploadStatus", "업로드 원본과 연결 분석을 삭제했습니다.", "ok");
        }
        state.historyLoaded = false;
        await loadRecentProjects(true);
        setStatus("historyStatus", "업로드 원본과 연결된 분석, 보고서 파일을 삭제했습니다.", "ok");
      } catch (err) {
        setStatus("historyStatus", `삭제하지 못했습니다. ${err.message}`, "error");
      }
    }

    function clearCurrentRun() {
      state.runId = null;
      state.recommendation = null;
      $("excelBtn").disabled = true;
      $("wordBtn").disabled = true;
      $("powerpointBtn").disabled = true;
      $("reviewBtn").disabled = true;
      $("downloadLinks").innerHTML = "";
      setStatus("reviewStatus", "분석 후 담당자 검토를 기록하세요.", "");
      resetAnalysisProgress();
      setStatus("runStatus", "", "");
      $("recommendationSummary").innerHTML = "";
      $("recommendationExplanation").innerHTML = "";
      $("candidateTable").className = "empty";
      $("candidateTable").textContent = "분석 결과가 없습니다.";
      renderTopics([]);
      setStatus("topicEditStatus", "", "");
      $("documentRows").textContent = "분석 후 응답을 확인할 수 있습니다.";
    }

    function clearProfile() {
      $("profileSummary").innerHTML = "";
      $("profileTable").className = "empty";
      $("profileTable").textContent = "업로드된 데이터가 없습니다.";
      $("textColumn").innerHTML = "";
      $("groupColumns").innerHTML = "";
      $("textColumn").disabled = true;
      $("groupColumns").disabled = true;
    }

    function setHistoryEmpty(message) {
      $("historyList").className = "empty";
      $("historyList").textContent = message;
    }

    function firstValue(record, keys, fallback = null) {
      for (const key of keys) {
        if (!record || record[key] === undefined || record[key] === null || record[key] === "") {
          continue;
        }
        if (Array.isArray(record[key]) && record[key].length === 0) {
          continue;
        }
        {
          return record[key];
        }
      }
      return fallback;
    }

    function formatDate(value) {
      if (!value) return null;
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return value;
      return date.toLocaleString("ko-KR");
    }

    function metric(label, value) {
      return `<div class="metric"><div class="label">${escapeHtml(label)}</div><div class="value">${escapeHtml(value)}</div></div>`;
    }

    function setBusy(id, busy) {
      const el = $(id);
      el.disabled = busy;
    }

    function setStatus(id, message, kind) {
      const el = $(id);
      el.textContent = message;
      el.className = `status ${kind || ""}`;
    }

    function startAnalysisProgress() {
      resetAnalysisProgress();
      const panel = $("analysisProgress");
      panel.hidden = false;
      analysisProgressStartedAt = Date.now();
      updateAnalysisProgress(5, "분석 중 · 경과 0초", "예상 5%");
      analysisProgressTimer = window.setInterval(() => {
        const elapsedSeconds = Math.max(1, Math.floor((Date.now() - analysisProgressStartedAt) / 1000));
        const estimated = Math.min(92, Math.round(8 + 84 * (1 - Math.exp(-elapsedSeconds / 24))));
        updateAnalysisProgress(
          estimated,
          `분석 중 · 경과 ${formatElapsed(elapsedSeconds)}`,
          `예상 ${estimated}%`
        );
      }, 800);
    }

    function completeAnalysisProgress() {
      clearAnalysisProgressTimer();
      $("analysisProgress").className = "analysis-progress complete";
      updateAnalysisProgress(100, "분석 완료", "100%");
      $("analysisProgressHint").textContent = "서버에서 분석 완료 응답을 받았습니다.";
    }

    function failAnalysisProgress() {
      clearAnalysisProgressTimer();
      const panel = $("analysisProgress");
      panel.className = "analysis-progress error";
      const current = Number($("analysisProgressBar").getAttribute("aria-valuenow") || 0);
      updateAnalysisProgress(current, "분석 중 오류가 발생했습니다", `${current}%에서 중단`);
      $("analysisProgressHint").textContent = "아래 오류 내용을 확인한 뒤 다시 실행해 주세요.";
    }

    function resetAnalysisProgress() {
      clearAnalysisProgressTimer();
      const panel = $("analysisProgress");
      panel.hidden = true;
      panel.className = "analysis-progress";
      $("analysisProgressHint").textContent = "진행률은 경과 시간에 따른 예상치이며, 실제 완료 여부는 서버 응답으로 확인합니다.";
      updateAnalysisProgress(0, "분석 준비 중", "예상 0%");
    }

    function clearAnalysisProgressTimer() {
      if (analysisProgressTimer !== null) {
        window.clearInterval(analysisProgressTimer);
        analysisProgressTimer = null;
      }
    }

    function updateAnalysisProgress(value, label, valueLabel) {
      const boundedValue = Math.max(0, Math.min(100, Number(value) || 0));
      $("analysisProgressLabel").textContent = label;
      $("analysisProgressValue").textContent = valueLabel;
      $("analysisProgressFill").style.width = `${boundedValue}%`;
      $("analysisProgressBar").setAttribute("aria-valuenow", String(boundedValue));
      $("analysisProgressBar").setAttribute("aria-valuetext", `${valueLabel}, ${label}`);
    }

    function formatElapsed(totalSeconds) {
      const minutes = Math.floor(totalSeconds / 60);
      const seconds = totalSeconds % 60;
      return minutes ? `${minutes}분 ${seconds}초` : `${seconds}초`;
    }

    async function readJson(res) {
      const text = await res.text();
      let payload = {};
      try { payload = text ? JSON.parse(text) : {}; } catch (_) {}
      if (!res.ok) {
        const detail = typeof payload.detail === "object" ? payload.detail?.message : payload.detail;
        // 서버가 만든 한국어 안내만 그대로 보여 주고, 그 밖의 오류 원문은 숨긴다.
        const guide = [400, 404].includes(res.status) && typeof detail === "string" && /[가-힣]/.test(detail) ? detail : "";
        const safeMessage = guide
          ? guide
          : res.status === 404
          ? "요청한 데이터를 찾을 수 없습니다."
          : res.status === 409
            ? (detail || "연결된 데이터가 있어 현재 요청을 완료할 수 없습니다.")
            : "요청을 처리하지 못했습니다. 입력과 설정을 확인해 주세요.";
        throw new Error(safeMessage);
      }
      return payload;
    }

    function escapeHtml(value) {
      return fmt(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
    }

    function escapeAttr(value) {
      return escapeHtml(value).replaceAll("`", "&#096;");
    }

    function shorten(value, limit) {
      const text = fmt(value).replace(/\s+/g, " ").trim();
      if (text.length <= limit) return text;
      return `${text.slice(0, Math.max(0, limit - 3)).trim()}...`;
    }
  </script>
</body>
</html>"""
    return (html.replace("__MODEL_OPTIONS__", json.dumps(ui_chat_presets(), ensure_ascii=False))
            .replace("__REVIEW_REASONS__", json.dumps(REVIEW_REASON_KO, ensure_ascii=False)))
