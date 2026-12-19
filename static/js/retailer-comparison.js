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
        title: row.title || "",
        image: row.image || "",
        rating: row.rating,
        reviews: row.reviews,
        delivery: row.delivery || "",
        snippet: row.snippet || ""
    });
    let offers = JSON.parse(data.textContent).map(normalise).filter(x => Number.isFinite(x.price) && x.price > 0);
    const storeLinks = JSON.parse(el("rcStoreLinks").textContent);
    function missingCards() {
        const found = new Set(offers.map(x => x.store.toLowerCase()));
        for (const store of storeLinks) {
            if (found.has(store.name.toLowerCase())) continue;
            const card = document.createElement("article");
            card.className = "rc-card";
            const heading = document.createElement("h4");
            heading.textContent = store.name;
            const message = document.createElement("p");
            message.textContent = "Price unavailable for this product.";
            const link = document.createElement("a");
            link.className = "rc-buy";
            link.href = store.url;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = "Search store →";
            card.append(heading, message, link);
            el("rcCards").append(card);
        }
    }
    function render() {
        const sorted = [...offers].sort((a,b) => a.price-b.price);
        const best = sorted[0];
        
        el("rcTotal").textContent = new Set(sorted.map(x => x.store.toLowerCase())).size;
        el("rcLowest").textContent = best ? money(best.price) : "—";
        el("rcSeller").textContent = best ? best.store : "";
        el("rcGap").textContent = best ? money(sorted[sorted.length-1].price-best.price) : "—";
        el("rcCards").replaceChildren();
        el("rcBars").replaceChildren();
        if (!best) {
            el("rcBars").textContent = "No matching prices to chart.";
            missingCards();
            return;
        }
        sorted.forEach((offer, index) => {
            const bar = document.createElement("div");
            bar.className = "rc-bar-row";
            const label = document.createElement("div");
            const seller = document.createElement("span");
            seller.textContent = offer.store;
            const amount = document.createElement("span");
            amount.textContent = money(offer.price);
            label.className = "rc-bar-label";
            label.append(seller, amount);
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
            if (/^https:\/\//i.test(offer.image)) {
                const photo = document.createElement("div");
                photo.className = "rc-offer-photo";
                const img = document.createElement("img");
                img.className = "rc-offer-img";
                img.alt = offer.title || "Product photo";
                img.loading = "lazy";
                img.src = offer.image;
                img.addEventListener("error", () => photo.remove(), {once:true});
                photo.append(img);
                card.append(photo);
            }
            const title = document.createElement("div");
            title.className = "rc-offer-title";
            title.textContent = offer.title || "Product listing";
            card.append(title);
            const price = document.createElement("div");
            price.className = "rc-price";
            price.textContent = money(offer.price);
            card.append(price);
            if (offer.rating && Number(offer.rating) > 0) {
                const rating = document.createElement("p");
                rating.textContent = "Product rating · " + offer.rating + "/5" +
                    (offer.reviews ? " (" + offer.reviews + " reviews)" : "");
                card.append(rating);
            }
            for (const detail of [offer.delivery, offer.snippet]) {
                if (!detail) continue;
                const line = document.createElement("p");
                line.textContent = detail;
                card.append(line);
            }
            if (/^https?:\/\//i.test(offer.url)) {
                const link = document.createElement("a");
                link.className = "rc-buy";
                link.href = offer.url;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.textContent = "View at " + offer.store + " →";
                card.append(link);
            }
            el("rcCards").append(card);
        });
        missingCards();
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
                el("rcResults").hidden = false;
                render();
                el("rcStatus").textContent = (result.reference
                    ? "Saved similar listings from " + result.checked_at + ". Prices may have changed. "
                    : "") + (result.related && offers.length
                    ? "Similar listings for " + result.comparison_name + ". Models and bundles may differ; check each listing. "
                    : "") + (offers.length ? "Checked " + result.checked_at + ". " : "No matching Indian offers returned. Open Search Indian stores directly to check availability. ") +
                    (offers.length < 2 ? "Fewer than two matching Indian stores found. " : "") +
                    "Confirm variant and final price at the store.";
            } else {
                offers = [];
                el("rcResults").hidden = false;
                render();
                el("rcStatus").textContent = result.status === "unconfigured"
                    ? "Add SERPAPI_KEY on the server for live search. Store search links are below."
                    : "Search unavailable or daily limit reached. Store search links are below.";
            }
        } catch (_) {
            offers = [];
            el("rcResults").hidden = false;
            render();
            el("rcStatus").textContent = "Search unavailable. Use the store links or try again later.";
        }
        finally { this.disabled = false; }
    });
    render();
    el("rcRefresh").click();
})();
