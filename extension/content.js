// Content script helper for scanning live form fields and injecting values reliably
// into both plain HTML and React/Angular controlled inputs.

window.__MOKSH_SCAN_FIELDS__ = function () {
  const isVisible = (el) => {
    const st = window.getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity || "1") === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const getLabel = (el) => {
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText) return lbl.innerText.trim().slice(0, 80);
    }
    const wrap = el.closest("label");
    if (wrap && wrap.innerText) return wrap.innerText.trim().slice(0, 80);
    const lb = el.getAttribute("aria-labelledby");
    if (lb) {
      const target = document.getElementById(lb);
      if (target && target.innerText) return target.innerText.trim().slice(0, 80);
    }
    return el.getAttribute("aria-label") || "";
  };

  const getContext = (el) => {
    let curr = el.parentElement;
    while (curr && curr !== document.body) {
      const h = curr.querySelector("h1, h2, h3, legend");
      if (h && h.innerText) return h.innerText.trim().slice(0, 80);
      curr = curr.parentElement;
    }
    return "";
  };

  const nodes = Array.from(
    document.querySelectorAll('input, select, textarea, [contenteditable="true"], [role="combobox"]')
  );

  const fields = [];
  let idx = 0;
  for (const el of nodes) {
    if (!isVisible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    // Strict security: never inspect or autofill password or hidden inputs
    if (type === "password" || type === "hidden" || type === "submit" || type === "file") continue;

    if (!el.dataset.autofillId) {
      el.dataset.autofillId = el.id || `af_field_${idx}`;
    }
    idx++;

    const options =
      tag === "select"
        ? Array.from(el.options)
            .map((o) => o.text.trim())
            .filter(Boolean)
            .slice(0, 20)
        : [];

    fields.push({
      field_id: el.dataset.autofillId,
      dom_id: el.id || "",
      tag,
      type: type || el.getAttribute("role") || tag,
      name: el.getAttribute("name") || "",
      label: getLabel(el),
      placeholder: el.getAttribute("placeholder") || "",
      role: el.getAttribute("role") || "",
      options,
      context: getContext(el),
    });
  }
  return { page_url: location.href, fields };
};

window.__MOKSH_INJECT_FIELDS__ = async function (items) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const setNativeValue = (el, value) => {
    const proto =
      el.tagName === "TEXTAREA"
        ? HTMLTextAreaElement.prototype
        : el.tagName === "SELECT"
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    const lastValue = el.value;
    if (descriptor && descriptor.set) {
      descriptor.set.call(el, value);
    } else {
      el.value = value;
    }
    // Reset React 16+ internal _valueTracker so React recognizes the new value as changed
    const tracker = el._valueTracker;
    if (tracker) {
      tracker.setValue(lastValue);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  };

  const results = [];
  for (const item of items) {
    const { field_id, dom_id, value } = item;
    let el = document.querySelector(`[data-autofill-id="${CSS.escape(field_id)}"]`);
    if (!el && dom_id) el = document.getElementById(dom_id);
    if (!el && field_id) el = document.getElementById(field_id);
    if (!el) {
      results.push({ field_id, ok: false, reason: "element_not_found" });
      continue;
    }

    try {
      const tag = el.tagName.toLowerCase();
      const role = (el.getAttribute("role") || "").toLowerCase();
      const type = (el.getAttribute("type") || "").toLowerCase();

      if (role === "combobox") {
        // Custom React/ARIA dropdown: click to open, locate matching option by text, click it
        el.click();
        await sleep(120);
        const options = Array.from(document.querySelectorAll('[role="option"], [role="listbox"] li'));
        const match = options.find(
          (o) => o.innerText.trim().toLowerCase() === String(value).trim().toLowerCase()
        ) || options.find((o) => o.innerText.toLowerCase().includes(String(value).toLowerCase()));
        if (match) {
          match.click();
          results.push({ field_id, ok: true, mode: "custom_combobox" });
        } else {
          results.push({ field_id, ok: false, reason: `option_not_found:${value}` });
        }
      } else if (tag === "select") {
        const opt = Array.from(el.options).find(
          (o) =>
            o.value.toLowerCase() === String(value).toLowerCase() ||
            o.text.trim().toLowerCase() === String(value).toLowerCase()
        );
        if (opt) {
          setNativeValue(el, opt.value);
          results.push({ field_id, ok: true, mode: "select" });
        } else {
          results.push({ field_id, ok: false, reason: `select_option_not_found:${value}` });
        }
      } else if (type === "checkbox") {
        const desired = ["true", "1", "yes", "on"].includes(String(value).toLowerCase());
        if (el.checked !== desired) {
          el.click();
        }
        results.push({ field_id, ok: true, mode: "checkbox" });
      } else if (el.getAttribute("contenteditable") === "true") {
        el.focus();
        el.innerText = String(value);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("blur", { bubbles: true }));
        results.push({ field_id, ok: true, mode: "contenteditable" });
      } else {
        setNativeValue(el, String(value));
        results.push({ field_id, ok: true, mode: "native_setter" });
      }
    } catch (err) {
      results.push({ field_id, ok: false, reason: String(err) });
    }
  }
  return results;
};
