() => {
    const tabs = ["chat", "search", "context"];
    const button = name => document.getElementById(name + "-tab-button");

    function openTab() {
        const name = location.pathname.split("/").filter(Boolean).pop();
        const tab = tabs.includes(name) ? name : "chat";
        if (location.pathname !== "/" + tab) {
            history.replaceState(history.state, "", "/" + tab + location.search + location.hash);
        }
        if (button(tab).getAttribute("aria-selected") !== "true") button(tab).click();
    }

    function connect() {
        if (!tabs.every(button)) {
            requestAnimationFrame(connect);
            return;
        }
        openTab();
        window.addEventListener("popstate", openTab);
        // Observe selection so mouse and keyboard navigation use the same history.
        const observer = new MutationObserver(() => {
            const tab = tabs.find(name => button(name).getAttribute("aria-selected") === "true");
            if (tab && location.pathname !== "/" + tab) {
                history.pushState(null, "", "/" + tab + location.search + location.hash);
            }
        });
        for (const name of tabs) observer.observe(button(name), {attributes: true, attributeFilter: ["aria-selected"]});
    }
    connect();
}
