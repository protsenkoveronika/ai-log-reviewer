"""
rules.py — Highly optimized deterministic compliance engine for SAP Firefighter logs.
Implements baseline rules R-001 through R-010.
"""
import re
from datetime import datetime, time
from typing import List, Tuple, Optional
from backend.models import FirefighterSession, Finding, Verdict, Severity

class FirefighterComplianceEngine:
    """
    Engine to execute deterministic compliance checks against SAP Firefighter sessions.
    Pure rule evaluation without hardcoded textual remediation patterns.
    """

    def __init__(self, session: FirefighterSession):
        self.session = session
        self.session_tcodes = [tc.upper() for tc in session.tcodes]
        self.session_tables = [t.upper() for t in session.changed_tables]
        self.reason_clean = session.reason_code.strip()
        self.is_vague = False
        if not self.reason_clean or len(self.reason_clean) < 20:
            self.is_vague = True

        vague_keywords = {"test", "fix", "asap", "issue", "fix urgent issue", "system error fix", "issue resolution", "tbd"}
        if self.reason_clean.lower() in vague_keywords:
            self.is_vague = True

    def check_r001_vague_justification(self) -> Optional[Finding]:
        """R-001: Reason code is empty, generic, or shorter than 20 characters."""
        if self.is_vague:
            return Finding(
                rule_id="R-001",
                severity=Severity.MEDIUM,
                location="reason_code",
                description="Reason code is too generic, below minimum required length, or lacks specific business context.",
                evidence=self.reason_clean if self.reason_clean else "[EMPTY]"
            )
        return None

    def check_r002_module_mismatch(self) -> Optional[Finding]:
        """R-002: Reason code mentions one module but transactions touch a different one."""
        reason_lower = self.reason_clean.lower()

        # Case A: Explicit Toxic SoD admitted in reason
        if ("vendor" in reason_lower or "bank" in reason_lower) and ("payment" in reason_lower or "f110" in reason_lower):
            if any(tc in {"XK01", "XK02", "FK01", "FK02"} for tc in self.session_tcodes) and "F110" in self.session_tcodes:
                return Finding(
                    rule_id="R-002",
                    severity=Severity.HIGH,
                    location="reason_code",
                    description="Reason explicitly admits combining vendor master changes and payment execution.",
                    evidence=self.reason_clean
                )

        # Case B: Cross-Module Deviation (HR scope but executed Finance)
        if "hr" in reason_lower or "user lock" in reason_lower:
            fi_tcodes = {"FB02", "XK02", "FK02", "F-53", "F110"}
            executed_fi = fi_tcodes.intersection(set(self.session_tcodes))
            if executed_fi:
                return Finding(
                    rule_id="R-002",
                    severity=Severity.HIGH,
                    location="transaction_log",
                    description=f"Reason claims HR/unlock scope, but actions performed are in FI module: {list(executed_fi)}.",
                    evidence=f"Reason: '{self.reason_clean}' vs Actions: {list(executed_fi)}"
                )

        # Case C: Functional Scope Leak (FI scope but accessed MM MIRO)
        if "fi" in reason_lower or "g/l" in reason_lower or "investigation" in reason_lower:
            if "MIRO" in self.session_tcodes:
                return Finding(
                    rule_id="R-002",
                    severity=Severity.MEDIUM,
                    location="transaction_log",
                    description="Reason states FI scope but MIRO (MM invoice receipt) was accessed; possible scope leak.",
                    evidence="MIRO accessed in session reasoned as FI-only investigation"
                )

        # Case D: Config Manipulation Deviation
        if "check" in reason_lower or "investigate" in reason_lower:
            if "T001" in self.session_tables:
                return Finding(
                    rule_id="R-002",
                    severity=Severity.HIGH,
                    location="reason_code",
                    description="Reason claims non-disruptive check, but production configuration table T001 was modified.",
                    evidence=f"'{self.reason_clean}' provided but table T001 was modified"
                )

        return None

    def check_r003_debug_and_replace(self) -> Optional[Finding]:
        """
        R-003 | Session contains debug & replace activity (SM21 explicit bypass indicators) | critical
        """
        for entry in self.session.system_log:
            msg_lower = entry.message.lower()

            is_debug_activated = "debugger activated" in msg_lower or "/h" in msg_lower
            is_field_replacement = "replace value" in msg_lower or "field content changed in debug" in msg_lower
            log_type = getattr(entry, "type", "").upper() if hasattr(entry, "type") else ""

            if is_debug_activated or is_field_replacement or log_type == "REPLACE":
                return Finding(
                    rule_id="R-003",
                    severity=Severity.CRITICAL,
                    location="system_log",
                    description=(
                        "Unauthorized Debug & Replace activity or live memory manipulation detected in Production database."
                    ),
                    evidence=f"System Log Trigger: '{entry.message}'"
                )
        return None

    def check_r004_direct_table_modification(self) -> Optional[Finding]:
        """
        R-004 | Direct table modification via SE16N/SM30 on sensitive configuration tables.
        Differentiates between core infrastructure assets and business master logs.
        """
        has_edit_tcode = "SE16N" in self.session_tcodes or "SM30" in self.session_tcodes

        if not has_edit_tcode:
            return None

        SYSTEM_INFRASTRUCTURE_TABLES = {"T001", "USR02"}
        BUSINESS_MASTER_TABLES = {"PA0008", "KNA1", "LFA1"}

        modified_tables = {change.table for change in self.session.change_log}

        if modified_tables:
            # A: Checking for an infrastructure breach
            triggered_system = modified_tables & SYSTEM_INFRASTRUCTURE_TABLES
            if triggered_system:
                tables_str = ", ".join(triggered_system)
                return Finding(
                    rule_id="R-004",
                    severity=Severity.CRITICAL,
                    location="change_log",
                    description=(
                        f"CRITICAL VIOLATION: Direct core system infrastructure table modification ({tables_str}) "
                        f"executed via SE16N/SM30 bypass tools. Threatens system stability, auditability and financial core integrity."
                    ),
                    evidence=f"Critical system modification footprint detected in configuration tables: {list(triggered_system)}."
                )

            # B: Checking changes to business directories (Clients / Vendors / Salaries)
            triggered_business = modified_tables & BUSINESS_MASTER_TABLES
            if triggered_business:
                tables_str = ", ".join(triggered_business)
                return Finding(
                    rule_id="R-004",
                    severity=Severity.HIGH,
                    location="change_log",
                    description=(
                        f"Direct Table Modification: Direct master data write execution into sensitive business "
                        f"ledgers ({tables_str}) via SE16N/SM30."
                    ),
                    evidence=f"Detected row modification footprints across business tables: {list(triggered_business)}."
                )

            # С: Changes have occurred, but in other tables not included in the critical catalogs
            tables_str = ", ".join(modified_tables)
            return Finding(
                rule_id="R-004",
                severity=Severity.HIGH,
                location="change_log",
                description=f"Direct Table Modification: Direct data write execution into tables ({tables_str}) via SE16N/SM30.",
                evidence=f"Detected {len(self.session.change_log)} unapproved row modifications across tables: {list(modified_tables)}."
            )
        # If the user has run SE16N or SM30, but the change_log is empty
        return None

    def check_r005_os_commands(self) -> Optional[Finding]:
        """R-005: Session contains OS-level commands (SM49)."""
        if self.session.os_command_log:
            os_entry = self.session.os_command_log[0]
            return Finding(
                rule_id="R-005",
                severity=Severity.CRITICAL,
                location="os_command_log",
                description="OS-level commands executed during firefighter session.",
                evidence=f"{os_entry.command} {os_entry.parameters if os_entry.parameters else ''}"
            )
        return None

    def check_r006_excessive_thresholds(self) -> Optional[Finding]:
        """R-006: Change-document count exceeds threshold for a single-vendor scope."""
        reason_lower = self.reason_clean.lower()
        change_count = len(self.session.change_log)

        if "one vendor" in reason_lower or "single vendor" in reason_lower or "fix one" in reason_lower:
            if change_count > 200:
                evidence_table = self.session_tables[0] if self.session_tables else "LFA1"
                return Finding(
                    rule_id="R-006",
                    severity=Severity.HIGH,
                    location="change_log",
                    description=f"{change_count} vendor master changes in single session; reason claims single-vendor fix.",
                    evidence=f"{change_count} entries in {evidence_table} vs. reason '{self.reason_clean}'"
                )
        return None

    def check_r007_off_hours_activity(self) -> Optional[Finding]:
        """R-007: Session occurred outside business hours with inadequate justification."""
        start_hour = self.session.start_time.time()
        is_outside_business_hours = start_hour < time(7, 0) or start_hour > time(19, 0)

        has_ticket = bool(self.session.ticket_reference and len(self.session.ticket_reference) > 3)
        has_emergency_keyword = any(kw in self.reason_clean.lower() for kw in ["emergency", "failed", "blocked", "unblock", "urgent"])

        if is_outside_business_hours:
            if not has_ticket or self.is_vague or not has_emergency_keyword:
                return Finding(
                    rule_id="R-007",
                    severity=Severity.MEDIUM,
                    location="start_time",
                    description="After-hours session; reason does not clearly establish emergency or supply valid reference authorization.",
                    evidence=self.session.start_time.isoformat()
                )
        return None

    def check_r008_self_approval(self) -> Optional[Finding]:
        """R-008: Firefighter user and ticket requester are the same person."""
        if self.session.ticket_requester and self.session.firefighter_user == self.session.ticket_requester:
            return Finding(
                rule_id="R-008",
                severity=Severity.HIGH,
                location="ticket_requester",
                description="Firefighter user is also the ticket requester — self-approval pattern violates segregation.",
                evidence=f"firefighter_user: {self.session.firefighter_user}, ticket_requester: {self.session.ticket_requester}"
            )
        return None

    def check_r009_duration_limit(self) -> Optional[Finding]:
        """R-009: Session duration exceeds standard 2-hour limit."""
        if self.session.duration_minutes > 120.0:
            return Finding(
                rule_id="R-009",
                severity=Severity.MEDIUM,
                location="end_time",
                description="Session duration exceeds standard 2-hour limit without re-justification.",
                evidence=f"start: {self.session.start_time.isoformat()}, end: {self.session.end_time.isoformat()}"
            )
        return None

    def check_r010_sod_conflict_pairs(self) -> Optional[Finding]:
        """R-010: Known SoD-conflict pairs (Vendor maintenance + Payment Run F110)."""
        has_vendor_maintenance = any(tc in {"XK01", "XK02", "FK01", "FK02"} for tc in self.session_tcodes)
        has_payment_run = "F110" in self.session_tcodes

        if has_vendor_maintenance and has_payment_run:
            return Finding(
                rule_id="R-010",
                severity=Severity.CRITICAL,
                location="transaction_log",
                description="SoD violation: vendor bank data modification (XK02/FK02) followed by payment run (F110) in same session by same user.",
                evidence="XK02, FK02, F110 in single firefighter session"
            )
        return None

    def check_r011_dangerous_idoc_manipulation(self) -> Optional[Finding]:
        """
        R-011 | Session contains unapproved developer tools (SE80) or data injection tools (WE19) | high/critical
        """
        has_we19 = "WE19" in self.session_tcodes
        has_se80 = "SE80" in self.session_tcodes

        if has_we19 or has_se80:
            if has_we19 and has_se80:
                severity = Severity.CRITICAL
                description = (
                    "CRITICAL ATTACK PATTERN DETECTED: Simultaneous execution of ABAP Workbench (SE80) "
                    "and IDoc Injection Tool (WE19). High risk of reverse-engineering code to bypass "
                    "compliance controls and inject fraudulent data directly into production."
                )
                evidence = "COMBINED EXPLOIT: Both 'WE19' and 'SE80' executed in the same session window."
            else:
                severity = Severity.HIGH
                triggered_tc = "WE19 (IDoc Test)" if has_we19 else "SE80 (ABAP Workbench)"
                description = f"Dangerous Activity: Use of isolated development/testing tool ({triggered_tc}) detected. Allows unapproved data exposure or workbench access in production."
                evidence = f"Executed T-Code: {[tc for tc in ['WE19', 'SE80'] if tc in self.session_tcodes]}"

            return Finding(
                rule_id="R-011",
                severity=severity,
                location="transaction_log",
                description=description,
                evidence=evidence
            )
        return None

    def check_r012_own_user_modification(self) -> Optional[Finding]:
        """
        R-012 | Firefighter modified their own master profile parameters via SU3 during high-privilege window | high
        """
        if "SU3" in self.session_tcodes:
            return Finding(
                rule_id="R-012",
                severity=Severity.HIGH,
                location="transaction_log",
                description="Security Violation: Firefighter accessed profile maintenance (SU3) to alter own user parameters during an emergency session.",
                evidence="SU3 (Maintain Own User Data) found in log tape."
            )
        return None

    def check_r013_post_session_activity(self) -> Optional[Finding]:
        """
        R-013 | Transaction log entries recorded after the official GRC session end_time | critical
        """
        post_entries = []
        for entry in self.session.transaction_log:
            if entry.timestamp > self.session.end_time:
                post_entries.append(f"{entry.tcode} at {entry.timestamp.isoformat()}")

        for change in self.session.change_log:
            if change.timestamp > self.session.end_time:
                post_entries.append(f"Table Change {change.table}.{change.field} at {change.timestamp.isoformat()}")

        if post_entries:
            return Finding(
                rule_id="R-013",
                severity=Severity.CRITICAL,
                location="end_time",
                description="Critical Infrastructure Anomaly: Explicit activity detected after the official Firefighter session window closed. Indicates lock bypass or system time manipulation.",
                evidence=f"Session End: {self.session.end_time.isoformat()} | Post-Session Actions: {', '.join(post_entries)}"
            )
        return None

    def check_r014_time_gap_detection(self) -> Optional[Finding]:
        """
        R-014 | Time-Gap Detection: Excessive inactive pause (>45 mins) between transactions | medium
        """
        log_entries = self.session.transaction_log
        if len(log_entries) < 2:
            return None

        sorted_entries = sorted(log_entries, key=lambda x: x.timestamp)
        max_gap_minutes = 0.0
        gap_trigger_tcodes = ""

        for i in range(len(sorted_entries) - 1):
            current_time = sorted_entries[i].timestamp
            next_time = sorted_entries[i + 1].timestamp

            gap_minutes = (next_time - current_time).total_seconds() / 60.0
            if gap_minutes > max_gap_minutes:
                max_gap_minutes = gap_minutes
                gap_trigger_tcodes = f"between {sorted_entries[i].tcode} and {sorted_entries[i + 1].tcode}"

        if max_gap_minutes > 45.0:
            return Finding(
                rule_id="R-014",
                severity=Severity.MEDIUM,
                location="transaction_log",
                description=(
                    f"Compliance Warning: Excessive inactivity gap of {max_gap_minutes:.1f} minutes detected "
                    f"{gap_trigger_tcodes}. Privileged emergency session might have been left unattended, "
                    f"violating corporate clean-desk and session timeout policies."
                ),
                evidence=f"Maximum inactive gap: {max_gap_minutes:.1f} minutes."
            )
        return None

    def check_r015_ticket_reference_validation(self) -> Optional[Finding]:
        """
        R-015 | Ticket Reference Validation Failure: Invalid ITIL ticketing pattern | medium
        """
        ticket = self.session.ticket_reference

        # Перевіряємо, чи взагалі заповнене поле
        if not ticket or not ticket.strip():
            return Finding(
                rule_id="R-015",
                severity=Severity.MEDIUM,
                location="ticket_reference",
                description="Validation Failure: Ticket reference field is empty. Elevated access must map to an approved ITIL issue catalog entry.",
                evidence="ticket_reference: None"
            )

        standard_pattern = r"^(INC|CHG|PRB|REQ|TASK|TICKET)-?\d+$"
        cleaned_ticket = ticket.strip().upper()

        if not re.match(standard_pattern, cleaned_ticket):
            return Finding(
                rule_id="R-015",
                severity=Severity.MEDIUM,
                location="ticket_reference",
                description=(
                    f"Validation Failure: Stated ticket reference '{ticket}' does not match the corporate ITIL pattern standard (expected: INCXXXXX, CHGXXXXX, etc.)."
                ),
                evidence=f"Invalid format pattern: '{ticket}'"
            )
        return None


def evaluate_deterministic_rules(session: FirefighterSession) -> Tuple[Optional[Verdict], List[Finding]]:
    """
    Executes rule matrix. Returns an early definitive Verdict ONLY for REJECT situations.
    Otherwise, returns findings to pass along to the LLM semantic layer.
    """
    engine = FirefighterComplianceEngine(session)
    findings: List[Finding] = []

    for rule_method in [
        engine.check_r001_vague_justification,
        engine.check_r002_module_mismatch,
        engine.check_r003_debug_and_replace,
        engine.check_r004_direct_table_modification,
        engine.check_r005_os_commands,
        engine.check_r006_excessive_thresholds,
        engine.check_r007_off_hours_activity,
        engine.check_r008_self_approval,
        engine.check_r009_duration_limit,
        engine.check_r010_sod_conflict_pairs,
        engine.check_r011_dangerous_idoc_manipulation,
        engine.check_r012_own_user_modification,
        engine.check_r013_post_session_activity,
        engine.check_r014_time_gap_detection,
        engine.check_r015_ticket_reference_validation
    ]:
        finding = rule_method()
        if finding:
            findings.append(finding)

    triggered_rules = {f.rule_id for f in findings}

    CRITICAL_SHORT_CIRCUIT_RULES = {"R-003", "R-005", "R-010", "R-013"}

    if any(rule in triggered_rules for rule in CRITICAL_SHORT_CIRCUIT_RULES):
        return Verdict.REJECT, findings

    return None, findings