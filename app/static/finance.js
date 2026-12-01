(function () {
    const searchInput = document.getElementById("finance-search");
    const categoryFilter = document.getElementById("finance-category-filter");
    const tableBody = document.getElementById("finance-table-body");
    const noResults = document.getElementById("finance-no-results");
    const rowCount = document.getElementById("finance-row-count");
    const exportLink = document.getElementById("finance-export");

    if (!searchInput || !categoryFilter || !tableBody || !exportLink) {
        return;
    }

    const rows = Array.from(tableBody.querySelectorAll("tr[data-search]"));
    const exportUrl = exportLink.href;

    function updateRows() {
        const searchTerm = searchInput.value.trim().toLocaleLowerCase();
        const categoryValue = categoryFilter.value;
        const selectedCategory = categoryValue.toLocaleLowerCase();
        let visibleCount = 0;

        rows.forEach(function (row) {
            const matchesSearch = row.dataset.search.includes(searchTerm);
            const matchesCategory = !selectedCategory ||
                row.dataset.category.toLocaleLowerCase() === selectedCategory;
            const isVisible = matchesSearch && matchesCategory;

            row.hidden = !isVisible;
            if (isVisible) {
                visibleCount += 1;
            }
        });

        if (noResults) {
            noResults.hidden = rows.length === 0 || visibleCount > 0;
        }
        if (rowCount) {
            rowCount.textContent = visibleCount + " of " + rows.length + " records";
        }

        const filteredExportUrl = new URL(exportUrl);
        if (searchInput.value.trim()) {
            filteredExportUrl.searchParams.set("search", searchInput.value.trim());
        }
        if (categoryValue) {
            filteredExportUrl.searchParams.set("category", categoryValue);
        }
        exportLink.href = filteredExportUrl.toString();
    }

    searchInput.addEventListener("input", updateRows);
    categoryFilter.addEventListener("change", updateRows);

    updateRows();
})();
