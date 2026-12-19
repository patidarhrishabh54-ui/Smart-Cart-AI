(() => {
    const data = document.getElementById("rcData");
    if (!data) return;
    const el = id => document.getElementById(id);
    const money = n => "₹" + Math.round(n).toLocaleString("en-IN");
    const colors = ["#2459df", "#e68a0a", "#773ce0", "#dc3434", "#315ac9", "#008db5"];
    const normalise = row => ({
        store: row.store || row.store_name || row.name || "Store",
        price: Number(row.price),
        url: row.url || row.product_url || "",
        title: row.title || ""
    });
    let offers = JSON.parse(data.textContent).map(normalise).filter(x => Number.isFinite(x.price) && x.price > 0);
    function render() {
        const sorted = [...offers].sort((a,b) => a.price-b.price);
        const best = sorted[0];
        el("rcCount").textContent = sorted.length ? sorted.length + " offers available" : "No saved offers available";
        el("rcTotal").textContent = new Set(sorted.map(x => x.store.toLowerCase())).size;
        el("rcLowest").textContent = best ? money(best.price) : "—";
        el("rcSeller").textContent = best ? best.store : "";
        el("rcGap").textContent = best ? money(sorted[sorted.length-1].price-best.price) : "—";
        el("rcCards").replaceChildren();
        el("rcBars").replaceChildren();
        if (!best) {
            el("rcBars").textContent = "Find current prices to see the chart.";
            return;
        }
        sorted.forEach((offer, index) => {
            const bar = document.createElement("div");
            bar.className = "rc-bar-row";
            const label = document.createElement("div");
            label.textContent = offer.store + " · " + money(offer.price);
            const track = document.createElement("div");
            track.className = "rc-bar-track";
            const fill = document.createElement("div");
            fill.className = "rc-bar-fill";
            fill.style.width = (offer.price / sorted[sorted.length-1].price * 100) + "%";
            fill.style.background = colors[index % colors.length];
            track.append(fill);
            bar.append(label, track);
            el("rcBars").append(bar);
        });
        const display = el("rcSort").value === "high" ? [...sorted].reverse() : sorted;
        display.forEach(offer => {
            const card = document.createElement("article");
            card.className = "rc-card" + (offer.price === best.price ? " rc-winner" : "");
            const heading = document.createElement("h4");
            heading.textContent = offer.store;
            card.append(heading);
            if (offer.price === best.price) {
                const badge = document.createElement("span");
                badge.className = "rc-badge";
                badge.textContent = "Lowest price";
                card.append(badge);
            }
            const price = document.createElement("div");
            price.className = "rc-price";
            price.textContent = money(offer.price);
            card.append(price);
            if (offer.title) {
                const title = document.createElement("p");
                title.textContent = offer.title;
                card.append(title);
            }
            if (/^https?:\/\//i.test(offer.url)) {
                const link = document.createElement("a");
                link.className = "rc-buy";
                link.href = offer.url;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.textContent = "Visit " + offer.store + " →";
                card.append(link);
            }
            el("rcCards").append(card);
        });
    }
    el("rcSort").addEventListener("change", render);
    el("rcRefresh").addEventListener("click", async function () {
        this.disabled = true;
        el("rcStatus").textContent = "Searching…";
        try {
            const response = await fetch("/api/products/" + data.dataset.productId + "/retailer-compare", {
                method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"
            });
            const result = await response.json();
            if (result.status === "ok") {
                offers = result.offers.map(normalise).filter(x => Number.isFinite(x.price) && x.price > 0);
                render();
                el("rcStatus").textContent = "Checked " + result.checked_at + ". " +
                    (offers.length < 2 ? "Fewer than two matching Indian stores found. " : "") +
                    "Confirm variant and final price at the store.";
            } else {
                el("rcStatus").textContent = result.status === "unconfigured"
                    ? "Add SERPAPI_KEY on the server for live search. Store search links are below."
                    : "Search unavailable or daily limit reached. Store search links are below.";
            }
        } catch (_) { el("rcStatus").textContent = "Search unavailable. Please try again later."; }
        finally { this.disabled = false; }
    });
    render();
})();
