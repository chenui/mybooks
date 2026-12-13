import sys
from PySide6.QtCore import QDate, QDateTime
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
import requests

from datetime import date
from PySide6.QtWidgets import QFileDialog


EYE_OPTIONS = ["OD（右眼）", "OS（左眼）", "OU（双眼）"]
DRUG_OPTIONS = ["阿柏西普 8mg", "阿柏西普 2mg", "康柏西普", "雷珠单抗", "法瑞西单抗", "其他"]
INSURANCE_OPTIONS = ["医保甲类", "医保乙类", "特病/谈判药品", "自费", "商业保险", "其他"]


class PatientManagerClient(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("眼科患者管理系统（PySide6 桌面端）")
        self.resize(1040, 720)
        self.patients_cache = []
        self._build_ui()

    def _headers(self) -> dict:
        token = self.token_input.text().strip()
        h = {"Content-Type": "application/json"}
        if token:
            h["X-API-Token"] = token
        return h

    def _base_url(self) -> str:
        return self.api_url_input.text().strip().rstrip("/")

    def _eye_code(self, combo: QComboBox) -> str:
        return combo.currentText().split("（")[0]

    def _current_patient_id(self) -> int | None:
        idx = self.patient_combo.currentIndex()
        if idx < 0:
            return None
        return self.patient_combo.itemData(idx)

    def _build_ui(self):
        root = QVBoxLayout(self)

        # 顶部连接与患者选择栏
        top_box = QGroupBox("NAS 后端连接与当前患者")
        top_layout = QHBoxLayout(top_box)

        self.api_url_input = QLineEdit("http://192.168.1.100:8000")
        self.api_url_input.setPlaceholderText("如 http://192.168.x.x:8000")
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("API_TOKEN（未启用可留空）")

        self.patient_combo = QComboBox()
        self.patient_combo.setMinimumWidth(240)
        self.patient_combo.currentIndexChanged.connect(self.refresh_overview)

        refresh_btn = QPushButton("连接并刷新患者")
        refresh_btn.clicked.connect(self.load_patients)

        top_layout.addWidget(QLabel("后端地址:"))
        top_layout.addWidget(self.api_url_input, 2)
        top_layout.addWidget(QLabel("Token:"))
        top_layout.addWidget(self.token_input, 1)
        top_layout.addWidget(QLabel("当前患者:"))
        top_layout.addWidget(self.patient_combo, 2)
        top_layout.addWidget(refresh_btn)
        root.addWidget(top_box)

        # 多标签页功能区
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_overview_tab(), "患者全览与针数统计")
        self.tabs.addTab(self._build_patient_tab(), "新增患者档案")
        self.tabs.addTab(self._build_exam_tab(), "检查结果录入")
        self.tabs.addTab(self._build_surgery_tab(), "手术与多针注射录入")
        self.tabs.addTab(self._build_appt_followup_tab(), "预约与复查管理")
        root.addWidget(self.tabs)

    def _build_overview_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        bar = QHBoxLayout()
        self.summary_label = QLabel("请点击上方“连接并刷新患者”加载数据")
        self.summary_label.setStyleSheet("font-weight: bold;")
        btn = QPushButton("刷新当前患者全览")
        btn.clicked.connect(self.refresh_overview)
        bar.addWidget(self.summary_label)
        bar.addStretch()
        bar.addWidget(btn)
        layout.addLayout(bar)

        self.overview_text = QTextEdit()
        self.overview_text.setReadOnly(True)
        layout.addWidget(self.overview_text)
        return w

    def _build_patient_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)

        self.p_name = QLineEdit()
        self.p_code = QLineEdit()
        self.p_gender = QComboBox()
        self.p_gender.addItems(["男", "女"])
        self.p_birth = QDateEdit(QDate(1960, 1, 1))
        self.p_birth.setCalendarPopup(True)
        self.p_birth.setDisplayFormat("yyyy-MM-dd")
        self.p_phone = QLineEdit()
        self.p_history = QLineEdit()
        self.p_notes = QLineEdit()

        save_btn = QPushButton("保存新患者")
        save_btn.clicked.connect(self.save_patient)

        form.addRow("姓名 *:", self.p_name)
        form.addRow("病案号:", self.p_code)
        form.addRow("性别:", self.p_gender)
        form.addRow("出生日期:", self.p_birth)
        form.addRow("联系电话:", self.p_phone)
        form.addRow("全身病史/过敏史:", self.p_history)
        form.addRow("备注:", self.p_notes)
        form.addRow("", save_btn)
        return w

    def _build_exam_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)

        self.e_date = QDateEdit(QDate.currentDate())
        self.e_date.setCalendarPopup(True)
        self.e_date.setDisplayFormat("yyyy-MM-dd")

        self.e_eye = QComboBox()
        self.e_eye.addItems(EYE_OPTIONS)

        self.e_bcva = QLineEdit()
        self.e_bcva.setPlaceholderText("例如 0.4、0.05、FC/30cm 或 68字母")

        self.e_cmt = QLineEdit()
        self.e_cmt.setPlaceholderText("数值（单位 μm），例如 345.5")

        self.e_notes = QLineEdit()

        save_btn = QPushButton("保存检查结果")
        save_btn.clicked.connect(self.save_exam)

        form.addRow("检查日期 *:", self.e_date)
        form.addRow("患病眼别 *:", self.e_eye)
        form.addRow("最好矫正视力 (BCVA):", self.e_bcva)
        form.addRow("黄斑中心区厚度 CMT (μm):", self.e_cmt)
        form.addRow("补充说明:", self.e_notes)
        form.addRow("", save_btn)
        return w

    def _build_surgery_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        form = QFormLayout()
        self.s_dt = QDateTimeEdit(QDateTime.currentDateTime())
        self.s_dt.setCalendarPopup(True)
        self.s_dt.setDisplayFormat("yyyy-MM-dd HH:mm")

        self.s_eye = QComboBox()
        self.s_eye.addItems(EYE_OPTIONS)

        self.s_proc = QLineEdit("玻璃体腔注药术")
        self.s_notes = QLineEdit()

        form.addRow("手术时间 *:", self.s_dt)
        form.addRow("患病眼别 *:", self.s_eye)
        form.addRow("手术方式 *:", self.s_proc)
        form.addRow("整体备注:", self.s_notes)
        layout.addLayout(form)

        bar = QHBoxLayout()
        add_btn = QPushButton("+ 添加一针/一条医保明细")
        del_btn = QPushButton("- 删除选中行")
        self.total_dose_label = QLabel("本次合计针数：0 针")
        self.total_dose_label.setStyleSheet("font-weight: bold;")
        add_btn.clicked.connect(lambda: self.add_dose_row("阿柏西普 8mg", 1, "医保乙类"))
        del_btn.clicked.connect(self.delete_dose_row)

        bar.addWidget(add_btn)
        bar.addWidget(del_btn)
        bar.addStretch()
        bar.addWidget(self.total_dose_label)
        layout.addLayout(bar)

        self.dose_table = QTableWidget(0, 4)
        self.dose_table.setHorizontalHeaderLabels(["眼内注射药物种类", "注射针数", "对应医保类别", "针次备注"])
        self.dose_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.dose_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.dose_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.dose_table)

        submit_btn = QPushButton("保存手术与多针注射记录")
        submit_btn.setMinimumHeight(36)
        submit_btn.clicked.connect(self.save_surgery)
        layout.addWidget(submit_btn)

        self.add_dose_row("阿柏西普 8mg", 1, "医保乙类")
        self.add_dose_row("阿柏西普 8mg", 1, "自费")
        return w

    def _build_appt_followup_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)

        self.af_kind = QComboBox()
        self.af_kind.addItems(["复查管理（Follow-up）", "预约管理（Appointment）"])

        self.af_eye = QComboBox()
        self.af_eye.addItems(EYE_OPTIONS)

        self.af_dt = QDateTimeEdit(QDateTime.currentDateTime().addDays(28))
        self.af_dt.setCalendarPopup(True)
        self.af_dt.setDisplayFormat("yyyy-MM-dd HH:mm")

        self.af_label = QLineEdit("术后1个月复查 OCT / BCVA")
        self.af_notes = QLineEdit()

        save_btn = QPushButton("保存预约 / 复查记录")
        save_btn.clicked.connect(self.save_appt_or_followup)

        form.addRow("管理类型:", self.af_kind)
        form.addRow("患病眼别:", self.af_eye)
        form.addRow("日期/时间 *:", self.af_dt)
        form.addRow("阶段/事由 *:", self.af_label)
        form.addRow("备注:", self.af_notes)
        form.addRow("", save_btn)
        return w

    def add_dose_row(self, drug: str = "", count: int = 1, insurance: str = "", note: str = ""):
        r = self.dose_table.rowCount()
        self.dose_table.insertRow(r)

        drug_cb = QComboBox()
        drug_cb.setEditable(True)
        drug_cb.addItems(DRUG_OPTIONS)
        if drug:
            drug_cb.setCurrentText(drug)

        cnt_sb = QSpinBox()
        cnt_sb.setRange(1, 50)
        cnt_sb.setValue(count)
        cnt_sb.valueChanged.connect(self.recalc_doses)

        ins_cb = QComboBox()
        ins_cb.setEditable(True)
        ins_cb.addItems(INSURANCE_OPTIONS)
        if insurance:
            ins_cb.setCurrentText(insurance)

        self.dose_table.setCellWidget(r, 0, drug_cb)
        self.dose_table.setCellWidget(r, 1, cnt_sb)
        self.dose_table.setCellWidget(r, 2, ins_cb)
        self.dose_table.setItem(r, 3, QTableWidgetItem(note))
        self.recalc_doses()

    def delete_dose_row(self):
        r = self.dose_table.currentRow()
        if r >= 0:
            self.dose_table.removeRow(r)
            self.recalc_doses()

    def recalc_doses(self):
        total = 0
        for r in range(self.dose_table.rowCount()):
            sb = self.dose_table.cellWidget(r, 1)
            if isinstance(sb, QSpinBox):
                total += sb.value()
        self.total_dose_label.setText(f"本次合计针数：{total} 针")

    def load_patients(self):
        try:
            resp = requests.get(f"{self._base_url()}/api/patients", headers=self._headers(), timeout=10)
            resp.raise_for_status()
            self.patients_cache = resp.json()
            self.patient_combo.blockSignals(True)
            self.patient_combo.clear()
            for p in self.patients_cache:
                label = f"#{p['id']} {p['name']} ({p.get('patient_code') or '无病案号'})"
                self.patient_combo.addItem(label, p["id"])
            self.patient_combo.blockSignals(False)
            if self.patients_cache:
                self.refresh_overview()
            else:
                self.summary_label.setText("已连接后端，当前暂无患者，请先在“新增患者档案”中添加。")
        except Exception as exc:
            QMessageBox.critical(self, "连接失败", f"无法获取患者列表：{exc}")

    def refresh_overview(self):
        pid = self._current_patient_id()
        if not pid:
            return
        try:
            resp = requests.get(f"{self._base_url()}/api/patients/{pid}/overview", headers=self._headers(), timeout=10)
            resp.raise_for_status()
            data = resp.json()
            p = data["patient"]
            s = data["summary"]
            ins_txt = "，".join(f"{k}:{v}针" for k, v in s["by_insurance"].items()) or "无"
            drug_txt = "，".join(f"{k}:{v}针" for k, v in s["by_drug"].items()) or "无"
            self.summary_label.setText(
                f"当前患者：{p['name']} | 累计总针数：{s['total_injections']} 针 | 按医保：[{ins_txt}] | 按药物：[{drug_txt}]"
            )

            lines = [
                f"=== 基本信息 ===",
                f"姓名：{p['name']} | 病案号：{p.get('patient_code') or '-'} | 性别：{p.get('gender') or '-'} | 出生日期：{p.get('birth_date') or '-'} | 电话：{p.get('phone') or '-'}",
                f"病史/备注：{p.get('medical_history') or '-'} / {p.get('notes') or '-'}",
                "",
                f"=== 眼科检查记录 ({len(data['examinations'])}) ===",
            ]
            for e in data["examinations"]:
                lines.append(
                    f"- [{e['exam_date']}] 眼别:{e['eye_side']} | BCVA:{e.get('bcva') or '-'} | CMT:{e.get('cmt_um') if e.get('cmt_um') is not None else '-'} μm | 备注:{e.get('notes') or ''}"
                )

            lines.append("")
            lines.append(f"=== 手术与眼内注射记录 ({len(data['surgeries'])}) ===")
            for sg in data["surgeries"]:
                dose_desc = "；".join(
                    f"{d['drug_name']} × {d['dose_count']}针 [{d['insurance_category']}]"
                    for d in sg.get("doses", [])
                )
                lines.append(
                    f"- [{sg['surgery_datetime']}] 眼别:{sg['eye_side']} | 术式:{sg['procedure_name']} | 合计:{sg['total_injections']}针 | 明细: {dose_desc}"
                )

            lines.append("")
            lines.append(f"=== 复查计划 ({len(data['followups'])}) ===")
            for f in data["followups"]:
                lines.append(
                    f"- 计划日期:{f['planned_date']} | 眼别:{f['eye_side']} | 阶段:{f.get('stage_label') or '-'} | 状态:{f['status']}"
                )

            lines.append("")
            lines.append(f"=== 预约记录 ({len(data['appointments'])}) ===")
            for a in data["appointments"]:
                lines.append(
                    f"- 时间:{a['appt_datetime']} | 眼别:{a['eye_side']} | 类型:{a['appt_type']} | 状态:{a['status']}"
                )

            self.overview_text.setPlainText("\n".join(lines))
        except Exception as exc:
            QMessageBox.critical(self, "加载失败", f"获取患者详情失败：{exc}")

    def save_patient(self):
        name = self.p_name.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请填写患者姓名。")
            return
        payload = {
            "name": name,
            "patient_code": self.p_code.text().strip() or None,
            "gender": self.p_gender.currentText(),
            "birth_date": self.p_birth.date().toString("yyyy-MM-dd"),
            "phone": self.p_phone.text().strip() or None,
            "medical_history": self.p_history.text().strip() or None,
            "notes": self.p_notes.text().strip() or None,
        }
        try:
            resp = requests.post(f"{self._base_url()}/api/patients", json=payload, headers=self._headers(), timeout=10)
            resp.raise_for_status()
            QMessageBox.information(self, "成功", "患者档案已保存。")
            self.p_name.clear()
            self.p_code.clear()
            self.load_patients()
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))

    def save_exam(self):
        pid = self._current_patient_id()
        if not pid:
            QMessageBox.warning(self, "提示", "请先在顶部选择患者。")
            return
        cmt_raw = self.e_cmt.text().strip()
        try:
            cmt_val = float(cmt_raw) if cmt_raw else None
        except ValueError:
            QMessageBox.warning(self, "格式错误", "黄斑中心区厚度请输入数字（如 320.5）。")
            return

        payload = {
            "patient_id": pid,
            "exam_date": self.e_date.date().toString("yyyy-MM-dd"),
            "eye_side": self._eye_code(self.e_eye),
            "bcva": self.e_bcva.text().strip() or None,
            "cmt_um": cmt_val,
            "notes": self.e_notes.text().strip() or None,
        }
        try:
            resp = requests.post(f"{self._base_url()}/api/examinations", json=payload, headers=self._headers(), timeout=10)
            resp.raise_for_status()
            QMessageBox.information(self, "成功", "检查结果已保存。")
            self.refresh_overview()
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))

    def save_surgery(self):
        pid = self._current_patient_id()
        if not pid:
            QMessageBox.warning(self, "提示", "请先在顶部选择患者。")
            return
        proc = self.s_proc.text().strip()
        if not proc:
            QMessageBox.warning(self, "提示", "请填写手术方式。")
            return

        doses = []
        for r in range(self.dose_table.rowCount()):
            drug_cb = self.dose_table.cellWidget(r, 0)
            cnt_sb = self.dose_table.cellWidget(r, 1)
            ins_cb = self.dose_table.cellWidget(r, 2)
            note_item = self.dose_table.item(r, 3)

            drug = drug_cb.currentText().strip() if drug_cb else ""
            ins = ins_cb.currentText().strip() if ins_cb else ""
            cnt = cnt_sb.value() if cnt_sb else 0
            note = note_item.text().strip() if note_item else ""

            if not drug or not ins or cnt <= 0:
                QMessageBox.warning(self, "校验失败", f"第 {r + 1} 行请完整填写药物种类、针数与医保类别。")
                return
            doses.append({
                "drug_name": drug,
                "dose_count": cnt,
                "insurance_category": ins,
                "notes": note or None,
            })

        payload = {
            "patient_id": pid,
            "surgery_datetime": self.s_dt.dateTime().toString("yyyy-MM-dd HH:mm"),
            "eye_side": self._eye_code(self.s_eye),
            "procedure_name": proc,
            "notes": self.s_notes.text().strip() or None,
            "doses": doses,
        }
        try:
            resp = requests.post(f"{self._base_url()}/api/surgeries", json=payload, headers=self._headers(), timeout=10)
            resp.raise_for_status()
            res_data = resp.json()
            QMessageBox.information(self, "成功", f"已保存记录（合计 {res_data.get('total_injections')} 针）。")
            self.refresh_overview()
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))

    def save_appt_or_followup(self):
        pid = self._current_patient_id()
        if not pid:
            QMessageBox.warning(self, "提示", "请先在顶部选择患者。")
            return
        label = self.af_label.text().strip()
        if not label:
            QMessageBox.warning(self, "提示", "请填写阶段或预约事由。")
            return

        dt_str = self.af_dt.dateTime().toString("yyyy-MM-dd HH:mm")
        is_followup = self.af_kind.currentIndex() == 0
        try:
            if is_followup:
                payload = {
                    "patient_id": pid,
                    "eye_side": self._eye_code(self.af_eye),
                    "planned_date": dt_str[:10],
                    "stage_label": label,
                    "notes": self.af_notes.text().strip() or None,
                }
                url = f"{self._base_url()}/api/followups"
            else:
                payload = {
                    "patient_id": pid,
                    "eye_side": self._eye_code(self.af_eye),
                    "appt_type": label,
                    "appt_datetime": dt_str,
                    "notes": self.af_notes.text().strip() or None,
                }
                url = f"{self._base_url()}/api/appointments"

            resp = requests.post(url, json=payload, headers=self._headers(), timeout=10)
            resp.raise_for_status()
            QMessageBox.information(self, "成功", "预约/复查记录已保存。")
            self.refresh_overview()
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))


# 在 _build_ui 的 top_layout 中增加两个按钮：
# export_btn = QPushButton("导出 Excel 报表")
# export_btn.clicked.connect(self.export_excel_report)
# due_btn = QPushButton("检查逾期复查")
# due_btn.clicked.connect(self.check_due_followups)
# top_layout.addWidget(export_btn)
# top_layout.addWidget(due_btn)


def export_excel_report(self):
    default_name = f"眼内注射汇总报表_{date.today().isoformat()}.xlsx"
    save_path, _ = QFileDialog.getSaveFileName(
        self,
        "保存 Excel 统计报表",
        default_name,
        "Excel 工作簿 (*.xlsx)",
    )
    if not save_path:
        return
    try:
        resp = requests.get(
            f"{self._base_url()}/api/reports/injections.xlsx",
            headers=self._headers(),
            timeout=20,
        )
        resp.raise_for_status()
        with open(save_path, "wb") as f:
            f.write(resp.content)
        QMessageBox.information(self, "导出成功", f"报表已保存至：\n{save_path}")
    except Exception as exc:
        QMessageBox.critical(self, "导出失败", f"导出 Excel 报表失败：{exc}")


def check_due_followups(self, silent_when_empty: bool = False):
    try:
        resp = requests.get(
            f"{self._base_url()}/api/followups/due",
            headers=self._headers(),
            timeout=10,
        )
        resp.raise_for_status()
        due_list = resp.json()
        if not due_list:
            if not silent_when_empty:
                QMessageBox.information(self, "复查提醒", "当前没有已到期或逾期的待复查患者。")
            return

        lines = [f"共发现 {len(due_list)} 条到期/逾期复查记录：\n"]
        for item in due_list[:20]:
            lines.append(
                f"• {item.get('patient_name')}（病案号:{item.get('patient_code') or '-'}）"
                f" | 眼别:{item.get('eye_side') or '-'} | 计划日期:{item.get('planned_date')}"
                f" | 阶段:{item.get('stage_label') or '-'} | 电话:{item.get('phone') or '-'}"
            )
        if len(due_list) > 20:
            lines.append(f"\n……还有 {len(due_list) - 20} 条未展开。")

        QMessageBox.warning(self, "复查到期/逾期提醒", "\n".join(lines))
    except Exception as exc:
        if not silent_when_empty:
            QMessageBox.critical(self, "提醒检查失败", f"无法查询逾期复查：{exc}")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = PatientManagerClient()
    win.show()
    sys.exit(app.exec())
