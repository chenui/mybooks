from datetime import date
import os
from pathlib import Path
import sqlite3
from typing import List, Optional

from io import BytesIO
from fastapi.responses import StreamingResponse
from openpyxl import Workbook

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

DB_PATH = Path(os.getenv("DB_PATH", "./data/clinic_patients.db"))
API_TOKEN = os.getenv("API_TOKEN", "").strip()

app = FastAPI(title="眼科患者与多针眼内注射管理系统", version="1.0.0")


def verify_token(x_api_token: Optional[str] = Header(default=None)):
    if API_TOKEN and x_api_token != API_TOKEN:
        raise HTTPException(status_code=401, detail="无效或缺失 X-API-Token")


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_code TEXT UNIQUE,
            name TEXT NOT NULL,
            gender TEXT,
            birth_date TEXT,
            phone TEXT,
            medical_history TEXT,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            eye_side TEXT DEFAULT 'OD',
            appt_type TEXT NOT NULL,
            appt_datetime TEXT NOT NULL,
            status TEXT DEFAULT 'scheduled',
            doctor TEXT,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS examinations_eye (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            exam_date TEXT NOT NULL,
            eye_side TEXT NOT NULL,
            bcva TEXT,
            cmt_um REAL,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS surgeries_ivi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            surgery_datetime TEXT NOT NULL,
            eye_side TEXT NOT NULL,
            procedure_name TEXT NOT NULL,
            total_injections INTEGER NOT NULL DEFAULT 0,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS injection_doses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            surgery_ivi_id INTEGER NOT NULL REFERENCES surgeries_ivi(id) ON DELETE CASCADE,
            drug_name TEXT NOT NULL,
            dose_count INTEGER NOT NULL CHECK (dose_count > 0),
            insurance_category TEXT NOT NULL,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS followups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
            surgery_ivi_id INTEGER REFERENCES surgeries_ivi(id) ON DELETE SET NULL,
            eye_side TEXT DEFAULT 'OD',
            planned_date TEXT NOT NULL,
            actual_date TEXT,
            stage_label TEXT,
            status TEXT DEFAULT 'pending',
            notes TEXT
        );
        """)


class PatientCreate(BaseModel):
    patient_code: Optional[str] = None
    name: str
    gender: Optional[str] = None
    birth_date: Optional[str] = None
    phone: Optional[str] = None
    medical_history: Optional[str] = None
    notes: Optional[str] = None


class AppointmentCreate(BaseModel):
    patient_id: int
    eye_side: str = "OD"
    appt_type: str
    appt_datetime: str
    status: str = "scheduled"
    doctor: Optional[str] = None
    notes: Optional[str] = None


class EyeExamCreate(BaseModel):
    patient_id: int
    exam_date: str
    eye_side: str
    bcva: Optional[str] = None
    cmt_um: Optional[float] = None
    notes: Optional[str] = None


class InjectionDoseIn(BaseModel):
    drug_name: str
    dose_count: int = Field(..., gt=0)
    insurance_category: str
    notes: Optional[str] = None


class SurgeryWithDosesCreate(BaseModel):
    patient_id: int
    surgery_datetime: str
    eye_side: str
    procedure_name: str
    notes: Optional[str] = None
    doses: List[InjectionDoseIn] = Field(default_factory=list)


class FollowupCreate(BaseModel):
    patient_id: int
    surgery_ivi_id: Optional[int] = None
    eye_side: str = "OD"
    planned_date: str
    actual_date: Optional[str] = None
    stage_label: Optional[str] = None
    status: str = "pending"
    notes: Optional[str] = None


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def _ensure_patient(conn: sqlite3.Connection, patient_id: int) -> None:
    row = conn.execute("SELECT id FROM patients WHERE id = ?", (patient_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"患者 ID={patient_id} 不存在")


@app.get("/api/health")
def health():
    return {"status": "ok", "auth_required": bool(API_TOKEN)}


@app.post("/api/patients", dependencies=[Depends(verify_token)])
def create_patient(item: PatientCreate):
    code = item.patient_code.strip() if item.patient_code else None
    with get_conn() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO patients (patient_code, name, gender, birth_date, phone, medical_history, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code or None, item.name.strip(), item.gender, item.birth_date, item.phone, item.medical_history, item.notes),
            )
            return {"id": cur.lastrowid, "name": item.name.strip()}
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=400, detail="病案号/患者编号已存在")


@app.get("/api/patients", dependencies=[Depends(verify_token)])
def list_patients(q: Optional[str] = None):
    with get_conn() as conn:
        if q and q.strip():
            like = f"%{q.strip()}%"
            rows = conn.execute(
                """
                SELECT * FROM patients
                WHERE name LIKE ? OR patient_code LIKE ? OR phone LIKE ?
                ORDER BY id DESC
                """,
                (like, like, like),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM patients ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


@app.get("/api/patients/{patient_id}/overview", dependencies=[Depends(verify_token)])
def get_patient_overview(patient_id: int):
    with get_conn() as conn:
        patient = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        if not patient:
            raise HTTPException(status_code=404, detail="患者不存在")

        appointments = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM appointments WHERE patient_id = ? ORDER BY appt_datetime DESC",
                (patient_id,),
            ).fetchall()
        ]
        examinations = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM examinations_eye WHERE patient_id = ? ORDER BY exam_date DESC",
                (patient_id,),
            ).fetchall()
        ]
        surgeries_rows = conn.execute(
            "SELECT * FROM surgeries_ivi WHERE patient_id = ? ORDER BY surgery_datetime DESC",
            (patient_id,),
        ).fetchall()
        surgeries = []
        insurance_summary: dict[str, int] = {}
        drug_summary: dict[str, int] = {}
        total_doses_all = 0

        for s in surgeries_rows:
            doses = [
                dict(d)
                for d in conn.execute(
                    "SELECT * FROM injection_doses WHERE surgery_ivi_id = ? ORDER BY id ASC",
                    (s["id"],),
                ).fetchall()
            ]
            for d in doses:
                cnt = int(d["dose_count"])
                total_doses_all += cnt
                ins = d["insurance_category"]
                drg = d["drug_name"]
                insurance_summary[ins] = insurance_summary.get(ins, 0) + cnt
                drug_summary[drg] = drug_summary.get(drg, 0) + cnt
            s_dict = dict(s)
            s_dict["doses"] = doses
            surgeries.append(s_dict)

        followups = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM followups WHERE patient_id = ? ORDER BY planned_date DESC",
                (patient_id,),
            ).fetchall()
        ]

        return {
            "patient": dict(patient),
            "summary": {
                "total_injections": total_doses_all,
                "by_insurance": insurance_summary,
                "by_drug": drug_summary,
            },
            "appointments": appointments,
            "examinations": examinations,
            "surgeries": surgeries,
            "followups": followups,
        }


@app.post("/api/appointments", dependencies=[Depends(verify_token)])
def create_appointment(item: AppointmentCreate):
    with get_conn() as conn:
        _ensure_patient(conn, item.patient_id)
        cur = conn.execute(
            """
            INSERT INTO appointments (patient_id, eye_side, appt_type, appt_datetime, status, doctor, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item.patient_id, item.eye_side, item.appt_type, item.appt_datetime, item.status, item.doctor, item.notes),
        )
        return {"id": cur.lastrowid}


@app.post("/api/examinations", dependencies=[Depends(verify_token)])
def create_examination(item: EyeExamCreate):
    with get_conn() as conn:
        _ensure_patient(conn, item.patient_id)
        cur = conn.execute(
            """
            INSERT INTO examinations_eye (patient_id, exam_date, eye_side, bcva, cmt_um, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item.patient_id, item.exam_date, item.eye_side, item.bcva, item.cmt_um, item.notes),
        )
        return {"id": cur.lastrowid}


@app.post("/api/surgeries", dependencies=[Depends(verify_token)])
def create_surgery_with_doses(item: SurgeryWithDosesCreate):
    total_doses = sum(d.dose_count for d in item.doses)
    with get_conn() as conn:
        _ensure_patient(conn, item.patient_id)
        cur = conn.execute(
            """
            INSERT INTO surgeries_ivi (patient_id, surgery_datetime, eye_side, procedure_name, total_injections, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item.patient_id, item.surgery_datetime, item.eye_side, item.procedure_name, total_doses, item.notes),
        )
        surgery_id = cur.lastrowid
        for d in item.doses:
            conn.execute(
                """
                INSERT INTO injection_doses (surgery_ivi_id, drug_name, dose_count, insurance_category, notes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (surgery_id, d.drug_name, d.dose_count, d.insurance_category, d.notes),
            )
        return {"id": surgery_id, "total_injections": total_doses}


@app.post("/api/followups", dependencies=[Depends(verify_token)])
def create_followup(item: FollowupCreate):
    with get_conn() as conn:
        _ensure_patient(conn, item.patient_id)
        cur = conn.execute(
            """
            INSERT INTO followups (patient_id, surgery_ivi_id, eye_side, planned_date, actual_date, stage_label, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.patient_id,
                item.surgery_ivi_id,
                item.eye_side,
                item.planned_date,
                item.actual_date,
                item.stage_label,
                item.status,
                item.notes,
            ),
        )
        return {"id": cur.lastrowid}


@app.get("/api/followups/due", dependencies=[Depends(verify_token)])
def list_due_followups(as_of: Optional[str] = None):
    cutoff = as_of or date.today().isoformat()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT f.*, p.name AS patient_name, p.patient_code, p.phone
            FROM followups f
            JOIN patients p ON f.patient_id = p.id
            WHERE f.status = 'pending' AND f.planned_date <= ?
            ORDER BY f.planned_date ASC
            """,
            (cutoff,),
        ).fetchall()
        return [dict(r) for r in rows]


WEB_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>眼科患者与眼内注射管理系统</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 20px; background: #f6f8fa; color: #1f2328; }
    .container { max-width: 1180px; margin: auto; }
    .card { background: #fff; border: 1px solid #d0d7de; border-radius: 8px; padding: 16px; margin-bottom: 16px; }
    h1 { font-size: 20px; margin: 0 0 12px; }
    h2 { font-size: 16px; margin: 0 0 10px; border-bottom: 1px solid #eaeef2; padding-bottom: 6px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
    label { font-size: 12px; color: #57606a; display: block; margin-bottom: 4px; }
    input, select, textarea { width: 100%; box-sizing: border-box; padding: 6px 8px; border: 1px solid #d0d7de; border-radius: 6px; }
    button { background: #0969da; color: #fff; border: none; border-radius: 6px; padding: 7px 14px; cursor: pointer; }
    button.secondary { background: #57606a; }
    button.danger { background: #cf222e; }
    table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 13px; }
    th, td { border: 1px solid #d0d7de; padding: 6px 8px; text-align: left; }
    th { background: #f6f8fa; }
    .row-actions { display: flex; gap: 8px; align-items: center; margin-top: 10px; }
    .badge { display: inline-block; background: #ddf4ff; color: #0969da; padding: 2px 8px; border-radius: 12px; font-size: 12px; margin-right: 6px; }
  </style>
</head>
<body>
<div class="container">
  <div class="card">
    <h1>眼科患者与眼内注射管理系统（Web 端）</h1>
    <div class="grid">
      <div><label>API Token（如服务端启用）</label><input id="apiToken" type="password" placeholder="未启用可留空" /></div>
      <div><label>搜索患者（姓名/病案号/电话）</label><input id="searchQ" placeholder="输入关键字后点刷新" /></div>
      <div><label>当前选中患者</label><select id="patientSelect" onchange="loadOverview()"></select></div>
    </div>
    <div class="row-actions">
      <button onclick="loadPatients()">刷新患者列表</button>
      <button class="secondary" onclick="loadOverview()">刷新当前患者详情</button>
    </div>
  </div>

  <div class="card">
    <h2>1. 新增患者档案</h2>
    <div class="grid">
      <div><label>姓名 *</label><input id="pName" /></div>
      <div><label>病案号</label><input id="pCode" /></div>
      <div><label>性别</label><select id="pGender"><option>男</option><option>女</option></select></div>
      <div><label>出生日期</label><input id="pBirth" type="date" /></div>
      <div><label>联系电话</label><input id="pPhone" /></div>
      <div><label>全身病史/备注</label><input id="pNotes" /></div>
    </div>
    <div class="row-actions"><button onclick="addPatient()">保存患者</button></div>
  </div>

  <div class="card">
    <h2>2. 录入检查结果（BCVA / 黄斑中心区厚度）</h2>
    <div class="grid">
      <div><label>检查日期 *</label><input id="eDate" type="date" /></div>
      <div><label>患病眼别 *</label><select id="eEye"><option value="OD">OD（右眼）</option><option value="OS">OS（左眼）</option><option value="OU">OU（双眼）</option></select></div>
      <div><label>最好矫正视力 (BCVA)</label><input id="eBcva" placeholder="如 0.5 或 65字母" /></div>
      <div><label>黄斑中心区厚度 CMT (μm)</label><input id="eCmt" type="number" step="0.1" /></div>
      <div><label>检查备注</label><input id="eNotes" /></div>
    </div>
    <div class="row-actions"><button onclick="addExam()">保存检查结果</button></div>
  </div>

  <div class="card">
    <h2>3. 录入手术与眼内注射（支持多针各自不同医保类别）</h2>
    <div class="grid">
      <div><label>手术时间 *</label><input id="sTime" type="datetime-local" /></div>
      <div><label>患病眼别 *</label><select id="sEye"><option value="OD">OD（右眼）</option><option value="OS">OS（左眼）</option><option value="OU">OU（双眼）</option></select></div>
      <div><label>手术方式 *</label><input id="sProc" value="玻璃体腔注药术" /></div>
      <div><label>整体备注</label><input id="sNotes" /></div>
    </div>
    <div class="row-actions">
      <button class="secondary" onclick="addDoseRow()">+ 添加一条针次/医保明细</button>
    </div>
    <table id="doseTable">
      <thead><tr><th>眼内注射药物种类</th><th>注射针数</th><th>对应医保类别</th><th>备注</th><th>操作</th></tr></thead>
      <tbody></tbody>
    </table>
    <div class="row-actions"><button onclick="addSurgery()">保存手术与注射记录</button></div>
  </div>

  <div class="card">
    <h2>4. 预约与复查管理</h2>
    <div class="grid">
      <div><label>记录类型</label><select id="afKind"><option value="followup">复查计划</option><option value="appointment">门诊/手术预约</option></select></div>
      <div><label>眼别</label><select id="afEye"><option value="OD">OD（右眼）</option><option value="OS">OS（左眼）</option><option value="OU">OU（双眼）</option></select></div>
      <div><label>日期/时间 *</label><input id="afDate" type="datetime-local" /></div>
      <div><label>类型/阶段说明 *</label><input id="afLabel" placeholder="如 术后1个月复查 / 注药预约" /></div>
      <div><label>备注</label><input id="afNotes" /></div>
    </div>
    <div class="row-actions"><button onclick="addApptOrFollowup()">保存预约/复查</button></div>
  </div>

  <div class="card">
    <h2>当前患者综合档案与统计汇总</h2>
    <div id="overviewBox">请先选择或创建患者</div>
  </div>
</div>

<script>
function headers() {
  const t = document.getElementById("apiToken").value.trim();
  const h = {"Content-Type": "application/json"};
  if (t) h["X-API-Token"] = t;
  return h;
}
async function api(url, opts = {}) {
  const res = await fetch(url, {...opts, headers: {...headers(), ...(opts.headers || {})}});
  if (!res.ok) {
    const txt = await res.text();
    alert("请求失败 (" + res.status + "): " + txt);
    throw new Error(txt);
  }
  return res.json();
}
function addDoseRow(drug="阿柏西普 8mg", count=1, ins="医保乙类") {
  const tb = document.querySelector("#doseTable tbody");
  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td><input class="d-drug" value="${drug}" /></td>
    <td><input class="d-cnt" type="number" min="1" value="${count}" /></td>
    <td><input class="d-ins" value="${ins}" placeholder="医保甲类/医保乙类/自费/特病等" /></td>
    <td><input class="d-note" /></td>
    <td><button class="danger" onclick="this.closest('tr').remove()">删除</button></td>
  `;
  tb.appendChild(tr);
}
async function loadPatients() {
  const q = document.getElementById("searchQ").value.trim();
  const list = await api("/api/patients" + (q ? "?q=" + encodeURIComponent(q) : ""));
  const sel = document.getElementById("patientSelect");
  sel.innerHTML = list.map(p => `<option value="${p.id}">#${p.id} ${p.name} (${p.patient_code || "无病案号"})</option>`).join("");
  if (list.length) await loadOverview();
}
async function addPatient() {
  await api("/api/patients", {
    method: "POST",
    body: JSON.stringify({
      name: document.getElementById("pName").value,
      patient_code: document.getElementById("pCode").value || null,
      gender: document.getElementById("pGender").value,
      birth_date: document.getElementById("pBirth").value || null,
      phone: document.getElementById("pPhone").value || null,
      notes: document.getElementById("pNotes").value || null
    })
  });
  alert("患者已保存");
  await loadPatients();
}
async function addExam() {
  const pid = Number(document.getElementById("patientSelect").value);
  const cmt = document.getElementById("eCmt").value;
  await api("/api/examinations", {
    method: "POST",
    body: JSON.stringify({
      patient_id: pid,
      exam_date: document.getElementById("eDate").value,
      eye_side: document.getElementById("eEye").value,
      bcva: document.getElementById("eBcva").value || null,
      cmt_um: cmt ? Number(cmt) : null,
      notes: document.getElementById("eNotes").value || null
    })
  });
  alert("检查结果已保存");
  await loadOverview();
}
async function addSurgery() {
  const pid = Number(document.getElementById("patientSelect").value);
  const doses = Array.from(document.querySelectorAll("#doseTable tbody tr")).map(tr => ({
    drug_name: tr.querySelector(".d-drug").value.trim(),
    dose_count: Number(tr.querySelector(".d-cnt").value),
    insurance_category: tr.querySelector(".d-ins").value.trim(),
    notes: tr.querySelector(".d-note").value.trim() || null
  }));
  await api("/api/surgeries", {
    method: "POST",
    body: JSON.stringify({
      patient_id: pid,
      surgery_datetime: document.getElementById("sTime").value.replace("T", " "),
      eye_side: document.getElementById("sEye").value,
      procedure_name: document.getElementById("sProc").value,
      notes: document.getElementById("sNotes").value || null,
      doses
    })
  });
  alert("手术与多针注射记录已保存");
  await loadOverview();
}
async function addApptOrFollowup() {
  const pid = Number(document.getElementById("patientSelect").value);
  const kind = document.getElementById("afKind").value;
  const dt = document.getElementById("afDate").value.replace("T", " ");
  if (kind === "followup") {
    await api("/api/followups", {
      method: "POST",
      body: JSON.stringify({
        patient_id: pid,
        eye_side: document.getElementById("afEye").value,
        planned_date: dt.slice(0, 10),
        stage_label: document.getElementById("afLabel").value,
        notes: document.getElementById("afNotes").value || null
      })
    });
  } else {
    await api("/api/appointments", {
      method: "POST",
      body: JSON.stringify({
        patient_id: pid,
        eye_side: document.getElementById("afEye").value,
        appt_type: document.getElementById("afLabel").value,
        appt_datetime: dt,
        notes: document.getElementById("afNotes").value || null
      })
    });
  }
  alert("已保存");
  await loadOverview();
}
async function loadOverview() {
  const pid = document.getElementById("patientSelect").value;
  if (!pid) return;
  const d = await api(`/api/patients/${pid}/overview`);
  const insBadges = Object.entries(d.summary.by_insurance).map(([k,v]) => `<span class="badge">${k}: ${v}针</span>`).join("");
  const drugBadges = Object.entries(d.summary.by_drug).map(([k,v]) => `<span class="badge">${k}: ${v}针</span>`).join("");
  document.getElementById("overviewBox").innerHTML = `
    <p><strong>${d.patient.name}</strong>（病案号：${d.patient.patient_code || "-"}，电话：${d.patient.phone || "-"}）</p>
    <p><strong>累计注射总针数：${d.summary.total_injections} 针</strong> ｜ 按医保：${insBadges || "无"} ｜ 按药物：${drugBadges || "无"}</p>
    <h3>检查记录 (${d.examinations.length})</h3>
    <table><tr><th>日期</th><th>眼别</th><th>BCVA</th><th>CMT (μm)</th><th>备注</th></tr>
      ${d.examinations.map(x => `<tr><td>${x.exam_date}</td><td>${x.eye_side}</td><td>${x.bcva||"-"}</td><td>${x.cmt_um??"-"}</td><td>${x.notes||""}</td></tr>`).join("")}
    </table>
    <h3>手术与眼内注射 (${d.surgeries.length})</h3>
    <table><tr><th>手术时间</th><th>眼别</th><th>手术方式</th><th>总针数</th><th>各针药物与医保明细</th></tr>
      ${d.surgeries.map(s => `<tr><td>${s.surgery_datetime}</td><td>${s.eye_side}</td><td>${s.procedure_name}</td><td>${s.total_injections}</td><td>${s.doses.map(i => `${i.drug_name} × ${i.dose_count}针 [${i.insurance_category}]`).join("；")}</td></tr>`).join("")}
    </table>
    <h3>复查计划 (${d.followups.length}) & 预约 (${d.appointments.length})</h3>
    <table><tr><th>类别</th><th>日期</th><th>眼别</th><th>说明</th><th>状态</th></tr>
      ${d.followups.map(f => `<tr><td>复查</td><td>${f.planned_date}</td><td>${f.eye_side}</td><td>${f.stage_label||""}</td><td>${f.status}</td></tr>`).join("")}
      ${d.appointments.map(a => `<tr><td>预约</td><td>${a.appt_datetime}</td><td>${a.eye_side}</td><td>${a.appt_type}</td><td>${a.status}</td></tr>`).join("")}
    </table>
  `;
}
addDoseRow("阿柏西普 8mg", 1, "医保乙类");
addDoseRow("阿柏西普 8mg", 1, "自费");
loadPatients();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index_page():
    return WEB_HTML

@app.get("/api/reports/injections.xlsx", dependencies=[Depends(verify_token)])
def export_injections_excel(as_of: Optional[str] = None):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                s.surgery_datetime,
                p.id AS patient_id,
                p.patient_code,
                p.name AS patient_name,
                p.phone,
                s.eye_side,
                s.procedure_name,
                d.drug_name,
                d.dose_count,
                d.insurance_category,
                d.notes AS dose_notes
            FROM injection_doses d
            JOIN surgeries_ivi s ON d.surgery_ivi_id = s.id
            JOIN patients p ON s.patient_id = p.id
            ORDER BY s.surgery_datetime DESC, d.id ASC
            """
        ).fetchall()

    wb = Workbook()

    # Sheet 1: 明细记录
    ws_detail = wb.active
    ws_detail.title = "注射明细"
    ws_detail.append([
        "手术时间", "患者ID", "病案号", "患者姓名", "联系电话",
        "患病眼别", "手术方式", "药物种类", "注射针数", "医保类别", "备注"
    ])

    by_patient: dict[str, dict] = {}
    by_drug: dict[str, int] = {}
    by_insurance: dict[str, int] = {}
    by_month: dict[str, int] = {}

    for r in rows:
        dt_str = str(r["surgery_datetime"] or "")
        month_key = dt_str[:7] if len(dt_str) >= 7 else "未知月份"
        cnt = int(r["dose_count"] or 0)
        drug = r["drug_name"] or "未填"
        ins = r["insurance_category"] or "未填"
        p_key = f"#{r['patient_id']} {r['patient_name']}"

        ws_detail.append([
            dt_str, r["patient_id"], r["patient_code"] or "", r["patient_name"], r["phone"] or "",
            r["eye_side"], r["procedure_name"], drug, cnt, ins, r["dose_notes"] or ""
        ])

        if p_key not in by_patient:
            by_patient[p_key] = {
                "patient_id": r["patient_id"],
                "patient_code": r["patient_code"] or "",
                "name": r["patient_name"],
                "phone": r["phone"] or "",
                "total_doses": 0,
                "latest_date": dt_str,
            }
        by_patient[p_key]["total_doses"] += cnt
        if dt_str > by_patient[p_key]["latest_date"]:
            by_patient[p_key]["latest_date"] = dt_str

        by_drug[drug] = by_drug.get(drug, 0) + cnt
        by_insurance[ins] = by_insurance.get(ins, 0) + cnt
        by_month[month_key] = by_month.get(month_key, 0) + cnt

    # Sheet 2: 按患者汇总
    ws_p = wb.create_sheet("按患者汇总")
    ws_p.append(["患者ID", "病案号", "患者姓名", "联系电话", "累计注射针数", "最近手术时间"])
    for item in sorted(by_patient.values(), key=lambda x: x["total_doses"], reverse=True):
        ws_p.append([
            item["patient_id"], item["patient_code"], item["name"],
            item["phone"], item["total_doses"], item["latest_date"]
        ])

    # Sheet 3: 按药物种类汇总
    ws_d = wb.create_sheet("按药物种类汇总")
    ws_d.append(["眼内注射药物种类", "累计注射针数"])
    for k, v in sorted(by_drug.items(), key=lambda x: x[1], reverse=True):
        ws_d.append([k, v])

    # Sheet 4: 按医保类别汇总
    ws_i = wb.create_sheet("按医保类别汇总")
    ws_i.append(["医保类别", "累计注射针数"])
    for k, v in sorted(by_insurance.items(), key=lambda x: x[1], reverse=True):
        ws_i.append([k, v])

    # Sheet 5: 按月份汇总
    ws_m = wb.create_sheet("按月份汇总")
    ws_m.append(["月份 (YYYY-MM)", "累计注射针数"])
    for k, v in sorted(by_month.items(), reverse=True):
        ws_m.append([k, v])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"ivi_report_{as_of or date.today().isoformat()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )