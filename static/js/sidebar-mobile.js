document.addEventListener("DOMContentLoaded", () => {
    const toggles = document.querySelectorAll("[data-sidebar-toggle]");
    const configuredSidebars = new Set();
    const mobile = window.matchMedia("(max-width: 991.98px)");

    toggles.forEach((toggle) => {
        const sidebarId = toggle.getAttribute("data-sidebar-toggle");
        const sidebar = document.getElementById(sidebarId);
        const overlay = document.querySelector(`[data-sidebar-overlay="${sidebarId}"]`);

        if (!sidebar || configuredSidebars.has(sidebarId)) {
            return;
        }
        configuredSidebars.add(sidebarId);

        const matchingToggles = document.querySelectorAll(`[data-sidebar-toggle="${sidebarId}"]`);
        const managerDrawer = sidebar.matches(".manager-ui #managerSidebar");
        let opener = null;
        const setExpanded = (expanded) => {
            matchingToggles.forEach((item) => item.setAttribute("aria-expanded", String(expanded)));
            if (managerDrawer) sidebar.inert = mobile.matches && !expanded;
        };

        const closeSidebar = (restoreFocus = false) => {
            sidebar.classList.remove("show");
            document.body.classList.remove("sidebar-open");
            setExpanded(false);
            if (managerDrawer && restoreFocus) opener?.focus({ preventScroll: true });
            opener = null;
        };

        const openSidebar = (trigger) => {
            sidebar.classList.add("show");
            document.body.classList.add("sidebar-open");
            setExpanded(true);
            if (managerDrawer) {
                opener = trigger;
                sidebar.focus({ preventScroll: true });
            }
        };

        matchingToggles.forEach((trigger) => {
            trigger.addEventListener("click", () => {
                if (sidebar.classList.contains("show")) {
                    closeSidebar(true);
                } else {
                    openSidebar(trigger);
                }
            });
        });

        if (overlay) {
            overlay.addEventListener("click", () => closeSidebar(true));
        }

        if (managerDrawer) {
            setExpanded(false);
            mobile.addEventListener("change", () => closeSidebar());
            document.addEventListener("keydown", (event) => {
                if (!sidebar.classList.contains("show") || !mobile.matches) return;
                if (event.key === "Escape") {
                    event.stopPropagation();
                    closeSidebar(true);
                }
                if (event.key !== "Tab") return;
                const controls = [...sidebar.querySelectorAll("a[href], button:not([disabled])")]
                    .filter((control) => !control.closest("[inert]"));
                const first = controls[0];
                const last = controls.at(-1);
                if (!sidebar.contains(document.activeElement)) {
                    event.preventDefault();
                    (event.shiftKey ? last : first)?.focus();
                } else if (event.shiftKey && [first, sidebar].includes(document.activeElement)) {
                    event.preventDefault();
                    last?.focus();
                } else if (!event.shiftKey && document.activeElement === last) {
                    event.preventDefault();
                    first?.focus();
                }
            });
        }

        sidebar.querySelectorAll("a").forEach((link) => {
            link.addEventListener("click", () => {
                if (window.innerWidth < 992) {
                    closeSidebar();
                }
            });
        });

        window.addEventListener("resize", () => {
            if (window.innerWidth >= 992) {
                closeSidebar();
            }
        });
    });

    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        document.querySelectorAll(".sidebar.show").forEach((sidebar) => {
            sidebar.classList.remove("show");
            document.body.classList.remove("sidebar-open");
            document.querySelectorAll(`[data-sidebar-toggle="${sidebar.id}"]`).forEach((toggle) => {
                toggle.setAttribute("aria-expanded", "false");
            });
        });
    });

    const managerSidebar = document.querySelector(".manager-ui #managerSidebar");
    managerSidebar?.setAttribute("data-disclosures", "");
    document.querySelectorAll(".manager-nav-trigger").forEach((trigger, index) => {
        if (managerSidebar?.contains(trigger)) {
            const submenu = trigger.nextElementSibling;
            submenu.id = `manager-navigation-group-${index}`;
            trigger.setAttribute("aria-controls", submenu.id);
            submenu.querySelector(".active")?.setAttribute("aria-current", "page");

            const setOpen = (open) => {
                trigger.setAttribute("aria-expanded", String(open));
                submenu.inert = !open;
            };
            setOpen(trigger.classList.contains("active"));
            trigger.addEventListener("click", () => setOpen(submenu.inert));
            return;
        }
        trigger.setAttribute("aria-expanded", "false");
        trigger.addEventListener("click", () => {
            const group = trigger.closest(".manager-nav-group");
            const isOpen = group.classList.toggle("is-open");
            trigger.setAttribute("aria-expanded", String(isOpen));
        });
    });
});
