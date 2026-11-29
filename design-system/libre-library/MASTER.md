# Design System Master File

> **LOGIC:** When building a specific page, first check `design-system/pages/[page-name].md`.
> If that file exists, its rules **override** this Master file.
> If not, strictly follow the rules below.

---

**Project:** Libre-Library
**Generated:** 2026-11-29 20:44:07
**Category:** Book & Reading Tracker

---

## Global Rules

### Color Palette

> **Brand decision (FE3):** Kept the existing Libre-Library **Indigo** primary brand (`#4F46E5`) on top of Swiss Modernism 2.0 spacing and semantic Light/Dark tokens, with WCAG 2.2 AA contrast (>= 4.5:1 for normal text).

| Role | Light Hex | Dark Hex | CSS Variable |
|------|-----------|----------|--------------|
| Surface (Page) | `#F8FAFC` | `#0F172A` | `--surface` |
| Surface Raised (Card) | `#FFFFFF` | `#1E293B` | `--surface-raised` |
| Surface Subtle | `#F1F5F9` | `#273449` | `--surface-subtle` |
| Text (Primary) | `#0F172A` | `#F8FAFC` | `--text` |
| Text Muted (>= 4.5:1) | `#475569` | `#CBD5E1` | `--text-muted` |
| Primary (Indigo) | `#4F46E5` | `#6366F1` | `--primary` |
| Primary Hover | `#4338CA` | `#818CF8` | `--primary-hover` |
| On Primary | `#FFFFFF` | `#FFFFFF` | `--on-primary` |
| Secondary | `#6366F1` | `#818CF8` | `--secondary` |
| Accent | `#7C3AED` | `#A78BFA` | `--accent` |
| Success | `#059669` | `#34D399` | `--success` |
| Warning | `#D97706` | `#FBBF24` | `--warning` |
| Danger | `#DC2626` | `#F87171` | `--danger` |
| Border | `#E2E8F0` | `#334155` | `--border` |
| Focus Ring | `#4F46E5` | `#818CF8` | `--focus-ring` |

### Typography

- **Font Stack (Offline LAN safe, PF4):** `'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif` (no external Google Fonts CDN calls).
- **Type Scale (FE4):**
  - Body text: `16px` (`1rem`), line-height `1.5`
  - Secondary text: `14px` (`0.875rem`)
  - Minimum metadata/caption: `12px` (`0.75rem`, Tailwind `text-xs`) — **no `9px`, `10px`, or `11px` text**
  - Page titles: fluid `clamp(1.375rem, 1.1rem + 1.2vw, 2rem)`
  - Reading prose measure: `65ch–75ch`

### Spacing Variables

| Token | Value | Usage |
|-------|-------|-------|
| `--space-xs` | `4px` / `0.25rem` | Tight gaps |
| `--space-sm` | `8px` / `0.5rem` | Icon gaps, inline spacing |
| `--space-md` | `16px` / `1rem` | Standard padding |
| `--space-lg` | `24px` / `1.5rem` | Section padding |
| `--space-xl` | `32px` / `2rem` | Large gaps |
| `--space-2xl` | `48px` / `3rem` | Section margins |
| `--space-3xl` | `64px` / `4rem` | Hero padding |

### Shadow Depths

| Level | Value | Usage |
|-------|-------|-------|
| `--shadow-sm` | `0 1px 2px rgba(0,0,0,0.05)` | Subtle lift |
| `--shadow-md` | `0 4px 6px rgba(0,0,0,0.1)` | Cards, buttons |
| `--shadow-lg` | `0 10px 15px rgba(0,0,0,0.1)` | Modals, dropdowns |
| `--shadow-xl` | `0 20px 25px rgba(0,0,0,0.15)` | Hero images, featured cards |

---

## Component Specs

### Buttons

```css
/* Primary Button */
.btn-primary {
  background: #D97706;
  color: #000000;
  padding: 12px 24px;
  border-radius: 8px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}

.btn-primary:hover {
  opacity: 0.9;
  transform: translateY(-1px);
}

/* Secondary Button */
.btn-secondary {
  background: transparent;
  color: #78716C;
  border: 2px solid #78716C;
  padding: 12px 24px;
  border-radius: 8px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}
```

### Cards

```css
.card {
  background: #FFFBEB;
  border-radius: 12px;
  padding: 24px;
  box-shadow: var(--shadow-md);
  transition: all 200ms ease;
  cursor: pointer;
}

.card:hover {
  box-shadow: var(--shadow-lg);
  transform: translateY(-2px);
}
```

### Inputs

```css
.input {
  padding: 12px 16px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  font-size: 16px;
  transition: border-color 200ms ease;
}

.input:focus {
  border-color: #78716C;
  outline: none;
  box-shadow: 0 0 0 3px #78716C20;
}
```

### Modals

```css
.modal-overlay {
  background: rgba(0, 0, 0, 0.5);
  backdrop-filter: blur(4px);
}

.modal {
  background: white;
  border-radius: 16px;
  padding: 32px;
  box-shadow: var(--shadow-xl);
  max-width: 500px;
  width: 90%;
}
```

---

## Style Guidelines

**Style:** Swiss Modernism 2.0

**Keywords:** Grid system, Helvetica, modular, asymmetric, international style, rational, clean, mathematical spacing

**Best For:** Corporate sites, architecture, editorial, SaaS, museums, professional services, documentation

**Key Effects:** display: grid, grid-template-columns: repeat(12 1fr), gap: 1rem, mathematical ratios, clear hierarchy

### Page Pattern

**Pattern Name:** Hero + Testimonials + CTA

- **Conversion Strategy:** Social proof before CTA. Use a concise set of verified testimonials with photo, name, and role. CTA after social proof. Provide previous/next and pause controls; stop rotation on focus, hover, and reduced motion; announce slide position. Previous/next buttons and keyboard controls must expose every slide without dragging.
- **CTA Placement:** Hero (sticky) + Post-testimonials
- **Section Order:** Hero > Problem statement > Solution overview > Testimonials carousel > CTA

---

## Anti-Patterns (Do NOT Use)

- ❌ Excessive decoration

### Additional Forbidden Patterns

- ❌ **Emojis as icons** — Use SVG icons (Heroicons, Lucide, Simple Icons)
- ❌ **Missing cursor:pointer** — All clickable elements must have cursor:pointer
- ❌ **Layout-shifting hovers** — Avoid scale transforms that shift layout
- ❌ **Low contrast text** — Maintain 4.5:1 minimum contrast ratio
- ❌ **Instant state changes** — Always use transitions (150-300ms)
- ❌ **Invisible focus states** — Focus states must be visible for a11y

---

## Pre-Delivery Checklist

Before delivering any UI code, verify:

- [ ] No emojis used as icons (use SVG instead)
- [ ] All icons from consistent icon set (Heroicons/Lucide)
- [ ] `cursor-pointer` on all clickable elements
- [ ] Hover states with smooth transitions (150-300ms)
- [ ] Light mode: text contrast 4.5:1 minimum
- [ ] Focus states visible for keyboard navigation
- [ ] `prefers-reduced-motion` respected
- [ ] Responsive: 375px, 768px, 1024px, 1440px
- [ ] No content hidden behind fixed navbars
- [ ] No horizontal scroll on mobile
