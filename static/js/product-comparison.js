(() => {
    const page = document.getElementById("productComparison");
    if (!page) return;
    const theme = document.getElementById("pcTheme");
    function setTheme(dark) {
        page.classList.toggle("pc-dark", dark);
        theme.setAttribute("aria-pressed", String(dark));
        theme.textContent = dark ? "Light mode" : "Dark mode";
    }
    try { setTheme(localStorage.getItem("smartcartCompareDark") === "true"); } catch (_) {}
    theme.addEventListener("click", () => {
        const dark = !page.classList.contains("pc-dark");
        setTheme(dark);
        try { localStorage.setItem("smartcartCompareDark", String(dark)); } catch (_) {}
    });
    const input = document.getElementById("pcQuery");
    const results = document.getElementById("pcSuggestions");
    let timer, controller;
    input.addEventListener("input", () => {
        clearTimeout(timer);
        if (controller) controller.abort();
        results.hidden = true;
        const query = input.value.trim();
        if (query.length < 2) return;
        timer = setTimeout(async () => {
            controller = new AbortController();
            try {
                const response = await fetch("/api/products?q=" + encodeURIComponent(query) + "&limit=6", {signal:controller.signal});
                const data = await response.json();
                results.replaceChildren();
                for (const product of data.products || []) {
                    const link = document.createElement("a");
                    link.href = "/add-to-compare/" + encodeURIComponent(product.id);
                    link.textContent = product.name;
                    results.append(link);
                }
                if (!results.childElementCount) results.textContent = "No products found.";
                results.hidden = false;
            } catch (_) {}
        }, 300);
    });
    document.addEventListener("click", event => {
        if (!event.target.closest(".pc-search")) results.hidden = true;
    });
})();
