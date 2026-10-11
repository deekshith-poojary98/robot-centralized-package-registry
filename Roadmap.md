Here’s a **clean, strong Cursor prompt** you can paste directly.
No fluff. No hype. Clear intent, justification, and a phased roadmap.
This is written like something a serious OSS maintainer or architect would hand to an AI.

---

### Cursor Prompt

**Project Name (working):** Robot Framework Library Registry (name can change later)

## Project Overview

This project aims to build a centralized, automated discovery and intelligence platform for Robot Framework libraries.

Robot Framework libraries today are distributed as regular Python packages on PyPI, which makes discovery difficult for users — especially beginners. There is no reliable way to:

* find all Robot Framework–compatible libraries,
* understand which ones are actively maintained,
* compare libraries by category or use case,
* preview keywords and documentation before installing.

The official Robot Framework website lists some external libraries, but the list is manually curated, incomplete, and quickly becomes outdated.

This project solves that by automatically detecting, indexing, and presenting Robot Framework libraries from PyPI in a structured, searchable, and continuously updated way — similar to how Flutter has a dedicated package view even though packages are technically Dart packages.

The goal is **not to replace PyPI**, but to act as a Robot Framework–aware intelligence layer on top of it.

---

## Why This Project Is Needed

### Current Problems

* PyPI search is generic and not Robot Framework–aware
* Naming conventions are inconsistent (`robotframework-*`, `rf-*`, etc.)
* Many libraries are abandoned but still discoverable
* No visibility into keyword coverage or library purpose
* No health indicators (maintenance, activity, compatibility)
* Beginners struggle to find the “right” library
* Documentation is scattered across GitHub, READMEs, and wiki pages

### What This Project Provides

* Automated discovery of Robot Framework libraries
* Structured metadata extraction
* Keyword-level visibility
* Maintenance and health signals
* Category-based browsing
* A single trusted discovery page for the RF ecosystem

---

## Core Concept

A **crawler + analyzer + UI** system that:

1. Scans PyPI for potential Robot Framework libraries
2. Detects whether a package actually supports Robot Framework
3. Extracts metadata and keyword information
4. Enriches data with GitHub activity and health signals
5. Presents everything in a clean, searchable web UI
6. Proper categorization of libs

---

## Detection Logic (High-Level)

A package is considered a Robot Framework library if one or more of the following are true:

* Package name contains `robotframework`
* Imports or uses `robot.api.deco.keyword`
* Defines `ROBOT_LIBRARY_SCOPE`
* Contains classes compatible with RF library loading
* Declares RF-related metadata in configuration
* Explicitly references Robot Framework in README or metadata

Detection should be heuristic-based, not manual.

---

## Data Collected Per Library

### Basic Info

* Package name
* Description
* Version
* PyPI URL
* Homepage / GitHub URL
* License
* Author

### Robot Framework–Specific Info

* Keyword count
* Keyword names
* Argument signatures
* Documentation strings
* Library scope
* Supported Robot Framework versions
* Python version compatibility

### Health & Maintenance Signals

* Last release date
* Release frequency
* GitHub stars
* Open issues
* Last commit date
* CI presence
* Documentation availability

---

## Target Users

* Beginners discovering Robot Framework
* Automation engineers choosing libraries
* Maintainers wanting visibility
* Teams evaluating dependency risk
* Contributors exploring the ecosystem

---

## Non-Goals

* Hosting or distributing Python packages
* Replacing PyPI
* Manual curation of libraries
* Becoming a package manager
* Forcing maintainers to change workflows

---

## Architecture (High Level)

### Backend

* Scheduled crawler (PyPI + GitHub)
* Metadata extraction pipeline
* RF keyword parser
* Storage layer (JSON / SQLite / Postgres)
* API exposing indexed data

### Frontend

* Searchable library directory
* Category filters
* Health indicators
* Library detail pages
* Keyword previews
* External links (PyPI, GitHub, docs)

---

## Phase-wise Roadmap

### Phase 1 — Foundation (MVP)

Goal: Prove automated discovery works.

* Scan PyPI for potential RF libraries
* Detect RF-compatible packages
* Extract:

  * name
  * description
  * version
  * last update
* Store results
* Simple web UI listing libraries
* Basic search and filter
* Link to PyPI / GitHub

✅ Outcome: “We can automatically find RF libraries.”

---

### Phase 2 — Robot Awareness

Goal: Make the system truly RF-specific.

* Parse Python modules to detect RF constructs
* Extract keyword metadata
* Keyword count per library
* Keyword name previews
* Detect library scope
* Surface RF-related metadata

✅ Outcome: Users can understand *what a library actually provides*.

---

### Phase 3 — Health & Quality Signals

Goal: Help users judge reliability.

* GitHub integration
* Stars, forks, issues
* Last commit date
* Release cadence
* Maintenance score (heuristic)
* Deprecated / inactive tagging

✅ Outcome: Users can avoid dead libraries.

---

### Phase 4 — Categorization & Discovery

Goal: Improve discoverability.

* Auto-category libraries by keyword patterns
* Manual override categories
* Tags (web, api, mobile, db, utils, etc.)
* Sorting and filtering
* Search ranking improvements

✅ Outcome: Fast discovery for real-world use cases.

---

### Phase 5 — Documentation Integration

Goal: Deep visibility into libraries.

* Integrate with robotdocgen-style extraction
* Render keyword documentation previews
* Argument and example rendering
* Markdown support
* Export links

✅ Outcome: Users can evaluate a library without installing it.

---

### Phase 6 — Community & Ecosystem

Goal: Sustainability and adoption.

* Submission requests
* Metadata corrections
* Maintainer verification
* Badges (“RF Verified”, “Actively Maintained”)
* Public API
* Optional CLI

---

## Long-Term Vision

Become the **single source of truth for Robot Framework libraries**, similar to:

* pub.dev for Flutter
* npmjs.com for JS
* crates.io for Rust

…but tailored specifically for Robot Framework’s ecosystem and workflow.

