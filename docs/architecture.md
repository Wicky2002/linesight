# Architecture

> Owner: architecture diagram issue. Replace this sketch with the real diagram (PNG/SVG in this folder).

```
Phone camera / browser
        │  video, photos, plain-language requests
        ▼
React + Vite frontend ──Firebase Auth──► roles (engineer, inspector, manager, admin)
        │  /api/*
        ▼
FastAPI backend
  ├─ time_study     → Gemini (video, fps setting) → cycles → SMV
  ├─ line_planning  → OR-Tools → assignment, bottleneck → Gemini explanation
  ├─ quality        → Gemini (piece + golden sample) → defects + cause step
  ├─ measurement    → ArUco + OpenCV scale ← Gemini points of measure → cm → spec check
  └─ workflows      → Gemini → workflow JSON → ADK coordinator + role helpers (fixed tools)
        │                                           │ approval gate, run limits
        ▼                                           ▼
Firestore (styles, operations, studies, inspections,   Gmail / Google Chat alerts,
batches, workflows, approvals, audit log)              Cloud Scheduler triggers
```
