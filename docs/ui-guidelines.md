# UI Guidelines

Migration Copilot — Visual & Interaction System
Dark Fintech-Meets-Ops Aesthetic, Exact Hex Palette, Typography, Component Specs & Accessibility
Design North Star: High-trust, audit-grade precision. Dealership controllers and migration specialists
must instantly distinguish between AI proposals (Teal), passed deterministic checks (Green),
warnings & money-touching items (Amber), and hard Tier 3 blocks (Red) — never by color alone,
always paired with icons, clear labels, and monospace identifiers.

## 1. Aesthetic Direction & Reference Apps
Visual Mood: Dark-mode-first, "fintech-meets-ops-dashboard" aligned to the Underthinkers
presentation deck. Deep navy surfaces replace pure black to prevent eye strain during long
reconciliation reviews, while crisp 1px borders define spatial hierarchy without visual clutter.
Information Density: Structured operational density — generous breathing room around financial
control totals and side-by-side diffs, paired with compact, scannable data tables for staging rows
and validation findings.
Dark vs. Light Mode: Dark mode is the sole primary mode for the web application (consistent with
operational consoles). Note: exported PDF Reconciliation Reports use a clean white-paper print
palette for executive signing and archiving.
Reference Applications:
Linear: Crisp dark borders, keyboard-first triage speed, clean status badges, and minimal visual
noise.
Stripe Dashboard / Mercury: Authoritative financial typography, tabular dollar alignment, and
unmistakable reconciliation states.
Datadog / Retool Ops Consoles: High-clarity pipeline steppers, filterable rule findings tables,
and side-by-side diff inspection.

## 2. Exact Color Palette (Hex Tokens)
Token Name Hex Value Tailwind / Role Exact Usage in App
--bg-canvas #0A1120 App Background Deep navy primary viewport canvas
behind all main workspace pages.
--bg-surface #111C33 Card / Sidebar Left sidebar, top utility bar, primary
panels, diff cards, and table headers.
--bg-elevated #192744 Hover / Modal Modal/drawer surfaces, table row hover
states, and active sidebar step highlight.
--border-subtle #243554 Default 1px Border Structural 1px dividers for cards, table
cells, inputs, and sidebar edges.

Token Name Hex Value Tailwind / Role Exact Usage in App
--text-primary #F1F5F9 Primary Copy Page headings, primary table values,
active labels, and dollar totals.
--text-secondary #94A3B8 Secondary Copy Descriptions, column headers, AI
reasoning text, and timestamps.
--text-muted #64748B Disabled / Meta Locked steps, placeholder inputs, and
subtle helper captions.
--accent-teal #14B8A6 AI / Primary CTA Primary action buttons, AI mapping
proposals, active pipeline step, Privacy
Wall icon.
--accent-teal-
hover
#0D9488 CTA Hover Hover/pressed state for primary Teal
buttons and active links.
--status-green #22C55E Passed / Tier 1 Tier 1 Auto-Applied badge, $0.00
unexplained dollars, passed rules, SHA-
256 verified seal.
--status-amber #F59E0B Warning / Money /
Tier 2
Tier 2 One-Click Approve, medium AI
confidence (0.60–0.84), quarantined
columns, money-touching flags.
--status-red #EF4444 Blocked / Tier 3 Tier 3 Human Review Queue, failed
VIN/RO/GL rules, locked export banner,
destructive wipe CTA.
Status Tint Rule: Badge backgrounds use 12% opacity of the status hue (e.g., rgba(239, 68, 68,
0.12)) paired with a 1px border at 35% opacity and bright readable status text so badges remain
crisp without visually overpowering the page.

## 3. Typography System
Primary UI Font: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif
for all headings, navigation, prose, and buttons.
Monospace Data Font: 'JetBrains Mono', 'Fira Code', ui-monospace, monospace for VINs,
customer/RO/GL IDs, rule IDs (RULE_RO_003), legacy column names (RO_TOT_AMT), SHA-256
hashes, JSON payloads, and all currency values.
Tabular Numerals Mandatory: Apply font-variant-numeric: tabular-nums to every dollar
column, row count, confidence score, and control total so decimals align vertically.

Text Role Font Family Size / Line-Height Weight Usage
Page Title (h1) Inter 24px / 32px 700 Top of every screen
(e.g., Human Review
Queue).
Section Title (h2) Inter 18px / 26px 600 Card headers, report
sections, modal titles.
Subheading (h3) Inter 15px / 22px 600 Diff panel headers, sub-
table titles.
Body Copy Inter 14px / 21px 400 Descriptions, AI
reasoning, modal copy.
Table Cell / Label Inter 13px / 18px 400 / 500 Table rows, form labels,
sidebar nav items.
KPI / Financial Total JetBrains Mono 22px / 28px 700 Control totals,
unexplained dollar
banner.
Data / Code / ID JetBrains Mono 12.5px / 18px 500 VINs, Rule IDs, legacy
headers, SHA-256 hash.
Badge / Kicker Inter 11.5px / 16px 600 Tier chips, confidence
badges, uppercase table
headers.

## 4. Layout Grid, Spacing, Radius & Elevation
Spacing Scale (4px Base Unit): 4px (micro icon gap), 8px (inline badge/button gap), 12px
(compact table cell padding), 16px (standard card inner padding), 24px (section gap and main
page padding), 32px (major layout blocks).
Border Radius: 4px for status chips, code tags, and table checkboxes; 6px for buttons and form
inputs; 8px for cards, diff panels, and alerts; 12px for modals and drawers.
Elevation & Shadows: Border-first hierarchy on dark navy surfaces. Standard cards use 1px solid
#243554 with no drop shadow. Only floating overlays (modals, slide-over drawers, dropdowns) use
a subtle dark backdrop scrim (rgba(5, 10, 20, 0.72)) and restrained elevation (0 12px 32px
rgba(0, 0, 0, 0.45)).

## 5. Core Component Style Guide
Component Visual & Interaction Specification
Tier Status Chips
TierBadge.tsx
Compact pill (height: 24px, radius: 4px, leading Lucide icon + uppercase
label):
• Tier 1 (Auto-Apply): Green tint, CheckCircle icon, text TIER 1 · AUTO-APPLIED.
• Tier 2 (One-Click): Amber tint, Zap icon, text TIER 2 · ONE-CLICK APPROVE.
• Tier 3 (Blocked): Red tint, ShieldAlert icon, text TIER 3 · HUMAN REVIEW. If
touches_money == true, append a second Amber lock pill: $ MONEY GATE.

Component Visual & Interaction Specification
Confidence Badges
ConfidenceBadge.t
sx
Monospace percentage + colored dot inside a bordered chip:
• High (≥ 0.85): Teal/Green dot + 94% · HIGH.
• Medium (0.60–0.84): Amber dot + 76% · REVIEW.
• Low / Quarantined (< 0.60): Red/Amber dot + QUARANTINED. Hovering reveals
Claude's 1-sentence reasoning tooltip.
Side-by-Side Diff Card
DiffCard.tsx
Full-width card on /review-queue split 50/50 vertically:
• Header Bar: Record ID (monospace), Rule ID badge (e.g., RULE_RO_003), Tier chip,
and $ MONEY GATE flag.
• Left Pane (Legacy Source): Subtle red-tinted left border, muted header "Legacy DMS
Value", exact raw fields and failing line-item breakdown.
• Right Pane (Proposed / Verified): Subtle teal-tinted left border, header "Verified /
Proposed Value", highlighted delta row (e.g., Variance: -$180.50 in bold
Amber/Red).
• Footer Action Bar: Mandatory audit comment input (required for Tier 3), Approve &
Resolve (Teal primary button) and Reject / Flag (Red outline button). Disabled with
lock tooltip if user role is not controller/admin on money items.
7-Step Pipeline Stepper
Layout.tsx
Vertical stepper inside the 240px left sidebar listing Steps 1–7 (1. Ingest →  7.
Report & Sign-Off). Each step displays a 22px numbered circle connected by a
1px vertical track: Pending (muted gray), Active (Teal fill + highlighted row),
Passed (Green check), Blocked (Red alert icon + pending count pill on Step 6).
Control-Totals Table
ControlTotalsTabl
e.tsx
High-contrast financial reconciliation grid on /report with columns: Entity /
Metric, Legacy Source Total, Verified Output Total, Approved
Adjustments, and Unexplained Variance. All numeric columns right-aligned
in JetBrains Mono with tabular-nums. Final summary row uses bold 15px
text; $0.00 variance renders in Green with a CheckCircle icon; any non-zero
variance renders in Red and locks export.
Sign-Off Stamp
SignOffStamp.tsx
Tamper-evident certificate card at the bottom of /report featuring a double-
bordered Green/Teal frame (border: 1px solid #14B8A6), ShieldCheck icon,
"CONTROLLER SIGNED & VERIFIED" header, controller name & role, ISO-8601 UTC
timestamp, full copyable 64-char SHA-256 fingerprint in monospace, and a "Copy
Hash" icon button.
Top Utility Indicators
Layout.tsx
Always-visible status pills in the 56px top bar: (1) Privacy Wall Active (Teal shield,
clickable to inspect masked payload), (2) Unexplained Dollars: $X.XX (Red if > $0,
Green if $0.00, clickable to jump to Tier 3 queue), and (3) Role Chip (clickable to
switch roles during demo).

## 6. Accessibility & Keyboard-First Review Flow
WCAG AA Contrast Minimum: All body text (#F1F5F9 on #0A1120 = 16.5:1; #94A3B8 on
#111C33 = 6.3:1) exceeds WCAG AA (4.5:1) standards. Status text inside tinted badges uses
lightened accessible shades (#4ADE80 green, #FBBF24 amber, #F87171 red) on dark surfaces.
Never Color Alone: Every Tier, rule failure, confidence level, and lock state pairs color with an
explicit Lucide icon and descriptive text label for color-blind accessibility.
Focus Visibility: All interactive elements render a crisp 2px solid #14B8A6 focus ring with 2px
offset on :focus-visible.

Keyboard-First Approval Shortcuts (/review-queue):
J / K — Move selection to Next / Previous item in the active queue.
A — Focus comment input (if required) or trigger Approve on Tier 2 one-click items.
R — Trigger Reject action on the focused item.
Esc — Close active modal or slide-over drawer.
ARIA & Semantics: Use native <table>, <th scope="col">, role="dialog" with focus traps
on modals, and aria-live="polite" on the Unexplained Dollars banner and pipeline progress
spinners.

## 7. Responsive Behavior
Breakpoint Priority Layout Behavior
Desktop (≥ 1280px) Primary Target Fixed 240px left sidebar, 56px top bar, full side-by-side
50/50 Diff Cards, multi-column data tables without
cramped wrapping.
Laptop / Tablet (768px–
1279px)
Supported Sidebar collapses to a 64px icon rail (expandable via
toggle). Diff Cards stack vertically (Legacy top, Proposed
bottom) below 1024px; wide tables scroll horizontally inside
a bordered container.
Mobile (< 768px) Graceful Fallback Displays a non-blocking info banner ("Controller review is
optimized for desktop") while keeping Report preview and
status cards readable in a single column.

## 8. Tailwind Configuration Snippet (frontend/tailwind.config.js)
theme: {
extend: {
colors: {
navy: { 950: '#0A1120', 900: '#111C33', 800: '#192744', 700: '#243554' },
teal: { 500: '#14B8A6', 600: '#0D9488' },
amber: { 400: '#FBBF24', 500: '#F59E0B' },
red: { 400: '#F87171', 500: '#EF4444' },
green: { 400: '#4ADE80', 500: '#22C55E' }
},
fontFamily: {
sans: ['Inter', 'system-ui', 'sans-serif'],
mono: ['JetBrains Mono', 'ui-monospace', 'monospace']
}
}
}

## 9. Assumptions
1. System Font Fallback: If offline during a project demo without Google Fonts loaded, the UI falls
back cleanly to native system sans-serif and monospace fonts while preserving exact spacing and
tabular-nums alignment.

## 2. Icon Library: All icons use lucide-react at a consistent 16px (inline/badges) or 20px
(navigation/headers) size with strokeWidth={1.75}.
3. Print vs. Screen Palette: While the web UI is dark-mode-only for operational clarity, the ReportLab
PDF Reconciliation Report uses a white background with deep navy (#0F172A) headers and teal
(#0D9488) accents so dealerships can print and archive it cleanly.
