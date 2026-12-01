(function () {
    document.querySelectorAll("[data-savings-goal-switcher]").forEach(function (switcher) {
        switcher.addEventListener("change", function () {
            if (switcher.value) {
                window.location.assign(switcher.value);
            }
        });
    });

    const historyPage = document.querySelector(".savings-history-page");
    const historyTable = document.querySelector(".savings-history-table");
    const rangeFilter = document.getElementById("savings-history-range");

    if (!historyPage || !historyTable || !rangeFilter) {
        return;
    }

    const rows = Array.from(historyTable.querySelectorAll("[data-history-row]"));
    const noResults = historyTable.querySelector(".savings-history-no-results");
    const countLabel = document.getElementById("savings-history-count");
    const previousButton = document.querySelector("[data-history-previous]");
    const nextButton = document.querySelector("[data-history-next]");
    const pageLabel = document.querySelector("[data-history-page]");
    const todayText = historyPage.dataset.today;
    const pageSize = 10;
    let currentPage = 1;

    if (!todayText) {
        console.error("Savings history is missing its reference date.");
        return;
    }

    function getCutoffDate() {
        if (rangeFilter.value === "all") {
            return null;
        }

        const parts = todayText.split("-").map(Number);
        const cutoff = new Date(Date.UTC(parts[0], parts[1] - 1, 1));
        cutoff.setUTCMonth(cutoff.getUTCMonth() - Number(rangeFilter.value));
        return cutoff.toISOString().slice(0, 10);
    }

    function renderHistory() {
        const cutoffDate = getCutoffDate();
        const visibleRows = rows.filter(function (row) {
            return cutoffDate === null ||
                (row.dataset.date >= cutoffDate && row.dataset.date <= todayText);
        });
        const pageCount = Math.max(1, Math.ceil(visibleRows.length / pageSize));
        currentPage = Math.min(currentPage, pageCount);

        rows.forEach(function (row) {
            row.hidden = true;
        });

        visibleRows
            .slice((currentPage - 1) * pageSize, currentPage * pageSize)
            .forEach(function (row) {
                row.hidden = false;
            });

        if (noResults) {
            noResults.hidden = rows.length === 0 || visibleRows.length > 0;
        }

        if (countLabel) {
            if (visibleRows.length === 0) {
                countLabel.textContent = rows.length
                    ? "No transactions match the selected date range."
                    : "No transactions yet.";
            } else {
                const first = (currentPage - 1) * pageSize + 1;
                const last = Math.min(currentPage * pageSize, visibleRows.length);
                countLabel.textContent =
                    "Showing " + first + " to " + last + " of " + visibleRows.length + " transactions";
            }
        }

        if (pageLabel) {
            pageLabel.textContent = String(currentPage);
        }
        if (previousButton) {
            previousButton.disabled = currentPage <= 1;
        }
        if (nextButton) {
            nextButton.disabled = currentPage >= pageCount;
        }
    }

    rangeFilter.addEventListener("change", function () {
        currentPage = 1;
        renderHistory();
    });

    if (previousButton) {
        previousButton.addEventListener("click", function () {
            currentPage = Math.max(1, currentPage - 1);
            renderHistory();
        });
    }

    if (nextButton) {
        nextButton.addEventListener("click", function () {
            currentPage += 1;
            renderHistory();
        });
    }

    renderHistory();
})();
