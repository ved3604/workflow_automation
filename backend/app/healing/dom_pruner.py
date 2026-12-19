import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List

from playwright.async_api import Page

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "page", "step",
    "to", "on", "in", "of", "a", "an", "is", "are", "be", "click", "fill", "enter",
}

EXTRACT_INTERACTIVE_JS = r"""
() => {
  const isVisible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') === 0) {
      return false;
    }
    if (el.hasAttribute('hidden') || el.getAttribute('aria-hidden') === 'true') {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  // Detect active modal/dialog: if one is open, restrict search strictly to it!
  const dialogs = Array.from(document.querySelectorAll('[role="dialog"], dialog[open], [aria-modal="true"], .modal-backdrop'))
    .filter(isVisible);
  const activeDialog = dialogs.length > 0 ? dialogs[dialogs.length - 1] : null;
  const root = activeDialog || document.body;

  const selectors = 'a, button, input, select, textarea, [role="button"], [role="combobox"], [role="option"], [role="checkbox"], [role="link"], [onclick]';
  const rawNodes = Array.from(root.querySelectorAll(selectors));

  const getAssociatedLabel = (el) => {
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText) return lbl.innerText.trim().slice(0, 80);
    }
    const parentLabel = el.closest('label');
    if (parentLabel && parentLabel.innerText) return parentLabel.innerText.trim().slice(0, 80);
    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      const target = document.getElementById(labelledBy);
      if (target && target.innerText) return target.innerText.trim().slice(0, 80);
    }
    return '';
  };

  const getNearestHeading = (el) => {
    let curr = el;
    while (curr && curr !== document.body) {
      const h = curr.querySelector ? curr.querySelector('h1, h2, h3, h4, legend') : null;
      if (h && h.innerText) return h.innerText.trim().slice(0, 80);
      curr = curr.parentElement;
    }
    return '';
  };

  const candidates = [];
  for (const el of rawNodes) {
    if (!isVisible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (type === 'hidden') continue;

    // Never leak password values or input values in general to the LLM
    const item = {
      tag,
      id: el.id || '',
      name: el.getAttribute('name') || '',
      type: type || '',
      role: el.getAttribute('role') || '',
      placeholder: (el.getAttribute('placeholder') || '').slice(0, 80),
      'aria-label': (el.getAttribute('aria-label') || '').slice(0, 80),
      'data-testid': el.getAttribute('data-testid') || '',
      text: (el.innerText || el.getAttribute('value') || '').replace(/\s+/g, ' ').trim().slice(0, 100),
      label: getAssociatedLabel(el),
      heading: getNearestHeading(el),
    };
    // Remove empty keys to save tokens
    for (const k of Object.keys(item)) {
      if (!item[k]) delete item[k];
    }
    candidates.push(item);
  }

  return {
    modal_active: Boolean(activeDialog),
    modal_id: activeDialog ? (activeDialog.id || activeDialog.getAttribute('role') || 'modal') : null,
    url: location.href,
    title: document.title,
    candidates,
  };
}
"""


@dataclass
class PrunedDOMResult:
    candidates: List[Dict[str, Any]]
    modal_active: bool
    modal_id: Any
    url: str
    title: str
    raw_html_chars: int
    pruned_chars: int
    est_tokens_raw: int
    est_tokens_pruned: int
    reduction_pct: float
    total_candidates_found: int
    kept_candidates: int

    def to_stats(self) -> Dict[str, Any]:
        return {
            "modal_active": self.modal_active,
            "modal_id": self.modal_id,
            "raw_html_chars": self.raw_html_chars,
            "pruned_chars": self.pruned_chars,
            "est_tokens_raw": self.est_tokens_raw,
            "est_tokens_pruned": self.est_tokens_pruned,
            "reduction_pct": self.reduction_pct,
            "total_candidates_found": self.total_candidates_found,
            "kept_candidates": self.kept_candidates,
        }

    def to_json_payload(self) -> str:
        return json.dumps(
            {
                "url": self.url,
                "title": self.title,
                "modal_active": self.modal_active,
                "elements": self.candidates,
            },
            ensure_ascii=False,
        )


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) > 1 and t not in STOPWORDS}


def score_candidate(candidate: Dict[str, Any], intent_tokens: set[str]) -> float:
    if not intent_tokens:
        return 1.0
    haystack = " ".join(str(v) for v in candidate.values())
    cand_tokens = _tokenize(haystack)
    overlap = len(intent_tokens & cand_tokens)
    # Slight boost for exact substring matches & strong semantic identifiers
    score = float(overlap)
    if candidate.get("id"):
        score += 0.3
    if candidate.get("data-testid") or candidate.get("data_testid"):
        score += 0.4
    if candidate.get("aria-label") or candidate.get("aria_label") or candidate.get("label"):
        score += 0.25
    if candidate.get("tag") in ("button", "input", "select", "textarea"):
        score += 0.2
    # Also boost partial stem matches (e.g. "submit" vs "submitted", "onboard" vs "onboarding")
    for it in intent_tokens:
        if any(it in ct or ct in it for ct in cand_tokens):
            score += 0.35
    return score


def prune_candidates_list(
    candidates: List[Dict[str, Any]],
    intent: str,
    raw_html_chars: int,
    modal_active: bool = False,
    modal_id: Any = None,
    url: str = "",
    title: str = "",
    max_elements: int = 40,
    max_tokens: int = 2000,
) -> PrunedDOMResult:
    intent_tokens = _tokenize(intent)
    ranked = sorted(
        candidates,
        key=lambda c: score_candidate(c, intent_tokens),
        reverse=True,
    )
    top = ranked[:max_elements]

    # Enforce hard ~2000 token budget (~4 chars per token)
    char_budget = max_tokens * 4
    kept: List[Dict[str, Any]] = []
    running_chars = 80  # wrapper JSON overhead
    for item in top:
        serialized = json.dumps(item, ensure_ascii=False)
        if running_chars + len(serialized) + 2 > char_budget and kept:
            break
        kept.append(item)
        running_chars += len(serialized) + 2

    pruned_text = json.dumps({"url": url, "title": title, "modal_active": modal_active, "elements": kept}, ensure_ascii=False)
    pruned_chars = len(pruned_text)
    raw_chars = max(raw_html_chars, pruned_chars, 1)
    est_raw = max(1, raw_chars // 4)
    est_pruned = max(1, pruned_chars // 4)
    reduction_pct = round(max(0.0, (1.0 - (pruned_chars / raw_chars)) * 100.0), 1)

    return PrunedDOMResult(
        candidates=kept,
        modal_active=modal_active,
        modal_id=modal_id,
        url=url,
        title=title,
        raw_html_chars=raw_chars,
        pruned_chars=pruned_chars,
        est_tokens_raw=est_raw,
        est_tokens_pruned=est_pruned,
        reduction_pct=reduction_pct,
        total_candidates_found=len(candidates),
        kept_candidates=len(kept),
    )


async def prune_page_dom(
    page: Page,
    intent: str,
    max_elements: int = 40,
    max_tokens: int = 2000,
) -> tuple[PrunedDOMResult, str]:
    """Extract & prune DOM from a live Playwright Page; returns (PrunedDOMResult, raw_html)."""
    raw_html = await page.content()
    extracted = await page.evaluate(EXTRACT_INTERACTIVE_JS)
    result = prune_candidates_list(
        candidates=extracted.get("candidates", []),
        intent=intent,
        raw_html_chars=len(raw_html),
        modal_active=bool(extracted.get("modal_active")),
        modal_id=extracted.get("modal_id"),
        url=extracted.get("url", ""),
        title=extracted.get("title", ""),
        max_elements=max_elements,
        max_tokens=max_tokens,
    )
    return result, raw_html
