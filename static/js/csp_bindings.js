(function () {
  window.scrollToLogin = function () {
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  function invoke(name, args, event) {
    if (!name || typeof window[name] !== "function") return;
    window[name].apply(null, args.concat([event]));
  }

  document.addEventListener("click", function (event) {
    const target = event.target.closest("[data-csp-click]");
    if (!target) return;
    event.preventDefault();
    let args = [];
    try {
      args = JSON.parse(target.dataset.cspArgs || "[]");
    } catch (_) {}
    invoke(target.dataset.cspClick, args, event);
  });

  document.addEventListener("submit", function (event) {
    const target = event.target;
    const name = target.dataset && target.dataset.cspSubmit;
    if (!name) return;
    invoke(name, [], event);
  });

  document.addEventListener("input", function (event) {
    const target = event.target;
    const name = target.dataset && target.dataset.cspInput;
    if (name) invoke(name, [], event);
  });

  document.addEventListener("change", function (event) {
    const target = event.target;
    const name = target.dataset && target.dataset.cspChange;
    if (name) invoke(name, target.value ? [target.value] : [], event);
  });

  document.addEventListener("error", function (event) {
    const target = event.target;
    if (!target || target.tagName !== "IMG") return;
    const fallback = target.dataset.cspFallback;
    if (fallback && target.src !== fallback) {
      target.onerror = null;
      target.src = fallback;
    }
  }, true);
})();
