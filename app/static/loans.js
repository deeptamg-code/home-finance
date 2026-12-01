(() => {
    const loanType = document.getElementById("loan_type");
    const repaymentMethod = document.getElementById("repayment_method");
    const dueDateGroup = document.querySelector("[data-due-date-group]");
    const firstDueDate = document.getElementById("first_due_date");
    const loanDate = document.getElementById("loan_date");

    if (loanType && repaymentMethod && dueDateGroup && firstDueDate) {
        const updateRepaymentMethod = () => {
            const previousValue = repaymentMethod.dataset.selected || repaymentMethod.value;
            const type = loanType.value;
            const method = type === "personal"
                ? { value: "flexible", label: "Flexible repayment" }
                : ["bank", "finance"].includes(type)
                    ? { value: "four_installments", label: "Four equal principal installments" }
                    : null;

            repaymentMethod.replaceChildren();
            if (method) {
                repaymentMethod.add(new Option(method.label, method.value));
                repaymentMethod.value = previousValue === method.value ? previousValue : method.value;
            } else {
                repaymentMethod.add(new Option("Select loan type first", ""));
            }

            const needsDueDate = type === "bank" || type === "finance";
            dueDateGroup.hidden = !needsDueDate;
            firstDueDate.required = needsDueDate;
            if (!needsDueDate && !firstDueDate.disabled) {
                firstDueDate.value = "";
            }
            if (loanDate && firstDueDate) {
                firstDueDate.min = loanDate.value;
            }
            repaymentMethod.dataset.selected = repaymentMethod.value;
        };

        loanType.addEventListener("change", updateRepaymentMethod);
        if (loanDate) {
            loanDate.addEventListener("change", () => {
                firstDueDate.min = loanDate.value;
            });
        }
        updateRepaymentMethod();
    }

    const rows = Array.from(document.querySelectorAll("[data-loan-row]"));
    const search = document.getElementById("loan-search");
    const typeFilter = document.getElementById("loan-type-filter");
    const statusFilter = document.getElementById("loan-status-filter");
    const noResults = document.getElementById("loan-no-results");
    const rowCount = document.getElementById("loan-row-count");

    if (rows.length) {
        const filterRows = () => {
            const searchText = search ? search.value.trim().toLocaleLowerCase() : "";
            const loanTypeValue = typeFilter ? typeFilter.value : "";
            const statusValue = statusFilter ? statusFilter.value : "";
            let visibleCount = 0;

            rows.forEach((row) => {
                const matches = (!searchText || row.dataset.search.includes(searchText))
                    && (!loanTypeValue || row.dataset.type === loanTypeValue)
                    && (!statusValue || row.dataset.status === statusValue);
                row.hidden = !matches;
                if (matches) visibleCount += 1;
            });

            if (noResults) noResults.hidden = visibleCount > 0;
            if (rowCount) {
                rowCount.textContent = `${visibleCount} loan${visibleCount === 1 ? "" : "s"}`;
            }
        };

        [search, typeFilter, statusFilter].filter(Boolean).forEach((control) => {
            control.addEventListener(control === search ? "input" : "change", filterRows);
        });
        filterRows();
    }

    const trendChart = document.querySelector(".loan-trend-chart");
    if (trendChart) {
        const line = trendChart.querySelector("[data-loan-chart-line]");
        const area = trendChart.querySelector("[data-loan-chart-area]");
        const chartLeft = 42;
        const chartRight = 784;
        const chartBottom = 178;
        const chartTop = 18;
        const allData = JSON.parse(trendChart.dataset.trendAll);

        const setChartRange = (range) => {
            trendChart.querySelectorAll("[data-loan-chart-point]").forEach((element) => element.remove());
            const visibleData = range === "6"
                ? allData.slice(-6)
                : range === "12"
                    ? allData.slice(-12)
                    : allData;
            const maximum = visibleData.reduce(
                (currentMaximum, point) => Math.max(currentMaximum, point.amount),
                1
            );
            const labelInterval = Math.max(1, Math.ceil(visibleData.length / 12));
            const visiblePoints = visibleData.map((point, index) => {
                const x = visibleData.length === 1
                    ? chartLeft
                    : chartLeft + ((chartRight - chartLeft) * index / (visibleData.length - 1));
                const y = chartBottom - ((point.amount / maximum) * (chartBottom - chartTop));
                const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
                circle.setAttribute("class", "loan-chart-point");
                circle.setAttribute("data-loan-chart-point", "");
                circle.setAttribute("cx", String(x));
                circle.setAttribute("cy", String(y));
                circle.setAttribute("r", "3.5");
                const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
                title.textContent = `${point.label} ${point.year}: ¥${point.amount.toLocaleString()}`;
                circle.appendChild(title);
                trendChart.appendChild(circle);

                if (
                    index % labelInterval === 0
                    || index === visibleData.length - 1
                    || (range === "all" && point.month === 1)
                ) {
                    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
                    label.setAttribute("class", "finance-chart-month");
                    label.setAttribute("x", String(x));
                    label.setAttribute("y", "205");
                    label.setAttribute("text-anchor", "middle");
                    label.setAttribute("data-loan-chart-point", "");
                    label.textContent = range === "all" && point.month === 1
                        ? `${point.label} '${String(point.year).slice(-2)}`
                        : point.label;
                    trendChart.appendChild(label);
                }

                return { x, y };
            });

            const pointString = visiblePoints.map((point) => `${point.x},${point.y}`).join(" ");
            if (line) line.setAttribute("points", pointString);
            if (area && visiblePoints.length) {
                area.setAttribute(
                    "d",
                    `M ${chartLeft},${chartBottom} L ${pointString.replace(/ /g, " L ")} L ${chartRight},${chartBottom} Z`
                );
            }
        };

        document.querySelectorAll("[data-loan-chart-range]").forEach((button) => {
            button.addEventListener("click", () => {
                document.querySelectorAll("[data-loan-chart-range]").forEach((rangeButton) => {
                    rangeButton.setAttribute("aria-pressed", String(rangeButton === button));
                });
                setChartRange(button.dataset.loanChartRange);
            });
        });
        setChartRange("12");
    }

    const installmentSelect = document.getElementById("installment_id");
    const paymentAmount = document.getElementById("amount");
    const remainingHint = document.getElementById("installment-remaining");
    if (installmentSelect && paymentAmount && remainingHint) {
        installmentSelect.addEventListener("change", () => {
            const option = installmentSelect.selectedOptions[0];
            const remaining = option ? option.dataset.remaining : "";
            if (!remaining) {
                paymentAmount.removeAttribute("max");
                remainingHint.textContent = "Choose an installment to see its remaining amount.";
                return;
            }
            paymentAmount.max = remaining;
            remainingHint.textContent = `Remaining for this installment: ¥${Number(remaining).toLocaleString()}.`;
        });
    }

    document.querySelectorAll("[data-print-page]").forEach((button) => {
        button.addEventListener("click", () => window.print());
    });
})();
