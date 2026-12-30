# Acme Corp Information Security & Access Control Policy (Fictional Sample)

> Notice: This is a fictional synthetic policy created solely for testing Hybrid Search RAG, exact control ID lookup, semantic search, and citation verification.

Version: 2.0 (Effective January 2026 — supersedes Version 1.4 dated March 2024)

## 1. Access Control (AC-2 & AC-6)

- **AC-2 (Account Management):** All production access requests require written manager approval and ticket reference format `SEC-XXXX`. Dormant accounts inactive for more than 45 days are automatically suspended; terminated staff access must be revoked within 2 hours of HR notification.
- **AC-6 (Least Privilege):** Engineers receive read-only staging access by default. Elevated production write access is granted via time-bound just-in-time tokens valid for a maximum of 4 hours.
- **MFA Requirement:** Phishing-resistant MFA (FIDO2 hardware key or passkey) is mandatory for source control, cloud consoles, and admin dashboards.

## 2. Incident Response & Escalation (IR-4 & IR-6)

- **Reporting SLA (IR-6):** Employees must report suspected phishing, credential exposure, or anomalous data access within **1 hour** for critical (SEV-1) incidents and within **24 hours** for low-severity (SEV-3) events. *(Note: Version 1.4 allowed 72 hours for SEV-3 events; Version 2.0 tightened this to 24 hours.)*
- **Escalation Path:** File ticket `INC-XXXX` in the Security Portal, notify `#sec-ops` for SEV-1/SEV-2 events, and page the on-call Incident Commander if confirmed customer data exposure occurs.
- **Containment (IR-4):** Compromised API keys must be rotated immediately and invalidated across all environments before post-incident review.

## 3. Data Classification & Retention

| Tier | Examples | External AI APIs Permitted? | Retention |
|---|---|---|---|
| Public | Released docs, blog posts | Yes | Indefinite |
| Internal | Runbooks, meeting notes | Approved enterprise tier only | 3 years |
| Confidential | Customer PII, credentials, contracts | **Prohibited** | Per legal hold |
