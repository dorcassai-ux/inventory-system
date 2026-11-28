# Grocery Inventory System - Complete User Manual and Technical Guide

This is the single official documentation for this project.  
It includes user operations, role workflows, deployment, maintenance, troubleshooting, and handover instructions.

---

## Table of Contents

- [1) System Overview](#1-system-overview)
- [2) Core Features](#2-core-features)
- [3) User Roles and Access](#3-user-roles-and-access)
- [4) First Login and Password Policy](#4-first-login-and-password-policy)
- [5) Daily User Manual (By Module)](#5-daily-user-manual-by-module)
- [6) Tax and Compliance Behavior](#6-tax-and-compliance-behavior)
- [7) Inventory and Stock Logic](#7-inventory-and-stock-logic)
- [8) Sales and POS Logic](#8-sales-and-pos-logic)
- [9) Accounting and Reporting Logic](#9-accounting-and-reporting-logic)
- [10) Data Integrity and Concurrency](#10-data-integrity-and-concurrency)
- [11) Offline and Network Behavior](#11-offline-and-network-behavior)
- [12) Setup and Deployment (Server Machine)](#12-setup-and-deployment-server-machine)
- [13) Client Machine Access (Browser Users)](#13-client-machine-access-browser-users)
- [14) Environment Variables Reference](#14-environment-variables-reference)
- [15) Backup and Restore Operations](#15-backup-and-restore-operations)
- [16) Troubleshooting Guide](#16-troubleshooting-guide)
- [17) Performance and Stability Recommendations](#17-performance-and-stability-recommendations)
- [18) Release and Handover Checklist](#18-release-and-handover-checklist)
- [19) Maintenance Commands](#19-maintenance-commands)
- [20) Documentation Governance](#20-documentation-governance)

---

## 1) System Overview

The Grocery Inventory System is a role-based, multi-user business application for:

- Product and stock management
- POS sales and invoicing
- Tax-aware accounting records
- Receivables/payables tracking
- Staff and payroll-related records
- Operational reporting

The system is designed for LAN deployment on a Windows server machine and browser access from other devices on the same network.

---

## 2) Core Features

- Role dashboards: Admin, Manager, Accountant, Stock Keeper, Salesperson
- Product catalog with category and optional attributes
- Multi-location inventory support
- Bulk/base unit handling and break-bulk operations
- Direct stock receiving and approval workflows
- POS with draft save, resume, and offline draft queue
- Credit sales, receivables, and supplier payable tracking
- Tax snapshots on transactions for historical consistency
- VAT/GRA compliance-oriented views and outputs
- Table pagination and responsive UI improvements

---

## 3) User Roles and Access

### Admin

- Full system control
- User management, roles, settings, audit logs, backups
- Role routing check page for dashboard mapping validation

### Manager

- Supervises sales/inventory operations
- Approves credit
- Manages suppliers and purchase-order related actions

### Accountant

- Expense, VAT, payables/receivables, reports
- Tax configuration and VAT-related reconciliation

### Stock Keeper

- Receives stock and handles inventory movement tasks
- Break-bulk and stock monitoring activities

### Salesperson

- POS sales, draft workflows, customer transactions, returns

Role-based redirect behavior is enforced at dashboard routing.

---

## 4) First Login and Password Policy

- Bootstrap admin is created during setup when enabled.
- On first login, forced password change is enforced for flagged users.
- New users created by admin can be flagged to change password at first login.
- Users can change password manually from the top-right user menu (`Profile` dropdown -> `Change Password`).

Security best practice:

- Do not keep default admin password in real deployments.
- Change it immediately after first login.

---

## 5) Daily User Manual (By Module)

### 5.1 Admin Daily Tasks

- Verify active sessions and audit logs
- Manage users and role assignment
- Review role routing check for mismatches
- Confirm backup status

### 5.2 Manager Daily Tasks

- Review sales summary and low-stock alerts
- Approve pending credits where applicable
- Monitor purchase and supplier activities

### 5.3 Accountant Daily Tasks

- Record/approve expenses
- Monitor receivables and supplier payables
- Review tax/VAT values and reports

### 5.4 Stock Keeper Daily Tasks

- Receive stock into correct locations
- Perform break-bulk as needed
- Monitor stock thresholds

### 5.5 Salesperson Daily Tasks

- Open POS and process sales
- Save drafts when needed
- Resume and complete pending drafts
- Process returns using defined workflow

---

## 6) Tax and Compliance Behavior

- Taxes are configured in tax management and applied at transaction time.
- Sales tax is snapshotted (`SaleTax`) for immutable historical records.
- Purchase-side tax snapshots are preserved for accounting references.
- Receipt and invoice templates use stored tax snapshots, not hardcoded values.
- Deleting or editing future tax master records does not alter past transactions.

---

## 7) Inventory and Stock Logic

- Base unit is authoritative stock unit.
- Bulk units convert via conversion factor.
- Break-bulk and direct receipt operations are transaction-protected.
- Critical update flows use database locking to avoid race conditions.
- Location-based stock flows support clearer warehouse/shelf accountability.

---

## 8) Sales and POS Logic

- POS supports product search and barcode scanning.
- Barcode input supports scanner terminators including `Enter` and `Tab`.
- Draft save supports offline queueing in browser storage.
- Draft queue auto-syncs when network reconnects.
- Cart/checkout reflects configured tax and current pricing rules.

Note:

- Full offline final sale posting is not yet fully queue-based; draft resilience is implemented.

---

## 9) Accounting and Reporting Logic

- Receivables and payables flows support operational accounting visibility.
- Expense and VAT components integrate into accountant dashboard/reporting.
- Historical cost and tax snapshots preserve audit consistency.
- Reports depend on transaction records at save time, not mutable master settings.

---

## 10) Data Integrity and Concurrency

- Multi-user safety implemented using:
  - transaction wrappers
  - row-level locking in critical updates
  - POST-only actions for state-changing operations
- This reduces duplicate apply, inconsistent stock updates, and race conditions.

Recommended database for multi-user production:

- PostgreSQL

SQLite is suitable only for light/limited concurrent use.

---

## 11) Offline and Network Behavior

### Offline support currently included

- LAN/offline-hosted architecture (no cloud required)
- POS draft queue in browser local storage
- Service worker caching for key UI assets/pages after first load

### Important

- First-time setup and first-time external asset cache may require internet.
- After initial successful load, cached assets improve offline continuity.

---

## 12) Setup and Deployment (Server Machine)

Primary deployment package:

- `ServerSetup_ClientSafe`

### Recommended deployment flow

1. Copy `ServerSetup_ClientSafe` to server machine.
2. Open folder on server machine.
3. Run `setup_lan_deployment.bat` as Administrator.
4. Wait until setup completes and URLs are shown.
5. Test `http://localhost:8000`.
6. Test LAN access from another device using printed IP URL.

### What setup script handles

- Python environment and dependencies
- PostgreSQL detection/install attempts (with configured fallback behavior)
- DB/app user setup (via helper script)
- Migrations, static collection, system checks
- Firewall rule for TCP 8000
- Startup task creation (`InventorySystemServer`)
- LAN IP detection and launch of server script

---

## 13) Client Machine Access (Browser Users)

Users on same network access:

- `http://<server-ip>:8000`

If access fails:

- Confirm server and client are on same LAN/subnet.
- Confirm Windows firewall rule for 8000 exists.
- Confirm server process is running.
- Confirm IP shown by startup output is valid.

---

## 14) Environment Variables Reference

Common keys (from `server.env` / `server.env.example`):

- `USE_POSTGRES`
- `USE_SQLITE_ON_PG_FAIL`
- `PGHOST`, `PGPORT`
- `PG_SUPERUSER`, `PG_SUPERPASS`
- `PG_DB_NAME`, `PG_DB_USER`, `PG_DB_PASS`
- `DJANGO_DB_ENGINE`
- `DJANGO_DB_NAME`, `DJANGO_DB_USER`, `DJANGO_DB_PASSWORD`, `DJANGO_DB_HOST`, `DJANGO_DB_PORT`
- `DJANGO_DEBUG`
- `DJANGO_ALLOWED_HOSTS`
- `DJANGO_SECRET_KEY`
- `DJANGO_LAN_HTTP_ONLY`
- `BOOTSTRAP_ADMIN_ENABLED`
- `BOOTSTRAP_ADMIN_USERNAME`
- `BOOTSTRAP_ADMIN_PASSWORD`
- `BOOTSTRAP_ADMIN_EMAIL`

Do not use double quotes in password values for installer compatibility.

---

## 15) Backup and Restore Operations

- Backup and restore functions are available from admin module.
- Backups should be copied off-machine on a regular schedule.
- Test restore process periodically on a non-production environment.

Minimum practice:

- Daily logical backup
- Weekly restore verification test

---

## 16) Troubleshooting Guide

### Login fails for admin

- Verify correct database credentials in active environment.
- Ensure migrations are applied.
- Re-run bootstrap admin helper if needed.

### Wrong dashboard after login

- Check user role in admin user management.
- Use Role Routing Check page to detect mismatch.

### Password change page appears unstyled

- Ensure project template directory precedence is configured.
- Hard refresh browser cache.

### Client cannot access server URL

- Check server IP, firewall rule, and server process status.
- Ensure no VPN/isolation network policy blocks LAN traffic.

### Setup script closes unexpectedly

- Re-run as Administrator.
- Check passwords for unsupported characters/quotes.
- Review command window output for exact failing step.

### HTTPS/SSL errors on LAN

- Use HTTP URL (`http://...`) for LAN mode.
- Keep `DJANGO_LAN_HTTP_ONLY=True` for local/LAN deployment mode.

---

## 17) Performance and Stability Recommendations

- Use PostgreSQL for production/multi-user usage.
- Keep Windows power profile from sleeping server.
- Keep startup task enabled and monitored.
- Archive large old data periodically if tables grow heavily.
- Monitor backup success and disk space.

---

## 18) Release and Handover Checklist

- [ ] `ServerSetup_ClientSafe` generated from latest code
- [ ] `server.env` sanitized in client package
- [ ] No live production DB file included for new deployments
- [ ] Setup script tested on clean machine
- [ ] Admin first-login/password-change flow confirmed
- [ ] Role-based dashboard routing confirmed
- [ ] LAN access tested from at least one client device
- [ ] Offline behavior validated (draft queue + cached UI)
- [ ] This guide included in package (`PROJECT_GUIDE.md`)

---

## 19) Maintenance Commands

From project root:

```bat
venv\Scripts\activate
python manage.py check
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py collectstatic --noinput
```

Package refresh:

```bat
build_setup_folder.bat
```

---

## 20) Documentation Governance

- This file is the single source of truth.
- Do not create duplicate project-level documentation files unless explicitly required.
- Any behavior change (UI, setup, security, workflow) must be reflected here.
