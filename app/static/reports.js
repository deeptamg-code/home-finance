document.addEventListener("DOMContentLoaded", function () {
    var printButton = document.querySelector("[data-report-print]");
    if (printButton) {
        printButton.addEventListener("click", function () {
            window.print();
        });
    }
});
