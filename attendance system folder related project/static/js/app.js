// Theme, mobile menu, confirm dialog, messages and the student filter.
document.getElementById("themeToggle")?.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("theme", next);
});

const menuButton = document.getElementById("menuButton");
const sidebar = document.getElementById("sidebar");

function setMenu(open) {
    sidebar.classList.toggle("open", open);
    menuButton.setAttribute("aria-expanded", String(open));
}

menuButton?.addEventListener("click", event => {
    event.stopPropagation();
    setMenu(!sidebar.classList.contains("open"));
});
document.addEventListener("click", event => {
    if (sidebar?.classList.contains("open") && !sidebar.contains(event.target)) setMenu(false);
});
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && sidebar) setMenu(false);
});

const courseSelect = document.getElementById("courseSelect");
courseSelect?.addEventListener("change", () => courseSelect.form.submit());

const dialog = document.getElementById("confirmDialog");
document.querySelectorAll("form[data-confirm]").forEach(form => {
    form.addEventListener("submit", event => {
        event.preventDefault();
        document.getElementById("confirmText").textContent = form.dataset.confirm;
        const ok = document.getElementById("confirmOk");
        ok.textContent = form.dataset.confirmLabel || "Confirm";
        ok.className = form.hasAttribute("data-danger") ? "solid-danger" : "";
        dialog.returnValue = "cancel";
        dialog.addEventListener("close", () => {
            if (dialog.returnValue === "ok") form.submit();
        }, { once: true });
        dialog.showModal();
    });
});

document.querySelectorAll(".toast").forEach(toast => {
    toast.querySelector("[data-dismiss]").addEventListener("click", () => toast.remove());
    if (!toast.classList.contains("error")) setTimeout(() => toast.remove(), 7000);
});

const search = document.getElementById("studentSearch");
if (search) {
    let filter = "all";
    const apply = () => {
        const text = search.value.trim().toLowerCase();
        let shown = 0;
        document.querySelectorAll("#studentsTable tbody tr").forEach(row => {
            row.hidden = !row.dataset.search.includes(text) || (filter === "risk" && row.dataset.risk !== "yes");
            shown += !row.hidden;
        });
        document.getElementById("noMatch").hidden = shown > 0;
    };
    search.addEventListener("input", apply);
    document.querySelectorAll("[data-filter]").forEach(chip => chip.addEventListener("click", () => {
        filter = chip.dataset.filter;
        document.querySelectorAll("[data-filter]").forEach(other => other.setAttribute("aria-pressed", String(other === chip)));
        apply();
    }));
}

if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.querySelectorAll(".tile .value").forEach(value => {
        const text = value.textContent.trim();
        const target = parseInt(text, 10);
        if (!target) return;
        const suffix = text.replace(String(target), "");
        const start = performance.now();
        const step = now => {
            const done = Math.min((now - start) / 700, 1);
            value.textContent = Math.round(target * (1 - (1 - done) ** 3)) + suffix;
            if (done < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
    });
}
