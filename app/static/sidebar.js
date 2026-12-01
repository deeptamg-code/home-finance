(function () {
    const shell = document.querySelector(".app-shell");
    const toggle = document.querySelector(".sidebar-toggle");
    const sidebar = document.getElementById("app-sidebar");
    const backdrop = document.querySelector(".sidebar-backdrop");

    if (!shell || !toggle || !sidebar || !backdrop) {
        return;
    }

    function setOpen(isOpen) {
        shell.classList.toggle("sidebar-open", isOpen);
        toggle.setAttribute("aria-expanded", String(isOpen));
        toggle.setAttribute("aria-label", isOpen ? "Close navigation" : "Open navigation");
        backdrop.tabIndex = isOpen ? 0 : -1;
    }

    toggle.addEventListener("click", function () {
        setOpen(toggle.getAttribute("aria-expanded") !== "true");
    });

    backdrop.addEventListener("click", function () {
        setOpen(false);
        toggle.focus();
    });

    sidebar.querySelectorAll("a, button").forEach(function (item) {
        item.addEventListener("click", function () {
            if (window.matchMedia("(max-width: 860px)").matches) {
                setOpen(false);
            }
        });
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && shell.classList.contains("sidebar-open")) {
            setOpen(false);
            toggle.focus();
        }
    });
})();
