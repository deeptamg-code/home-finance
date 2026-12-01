document.querySelectorAll(".signup-password-toggle").forEach(function (toggle) {
    const inputId = toggle.getAttribute("aria-controls");
    const passwordInput = document.getElementById(inputId);

    if (!passwordInput) {
        console.error("Signup password input not found:", inputId);
        return;
    }

    toggle.addEventListener("click", function () {
        const showPassword = passwordInput.type === "password";
        passwordInput.type = showPassword ? "text" : "password";
        toggle.setAttribute("aria-pressed", String(showPassword));
        toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
        toggle.classList.toggle("is-visible", showPassword);
    });
});
