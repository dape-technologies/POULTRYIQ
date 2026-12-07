(() => {
    const canvas = document.getElementById("manager-egg-chart");
    const source = document.getElementById("manager-egg-series");
    if (!canvas || !source || !window.Chart) return;

    const series = JSON.parse(source.textContent);
    const container = canvas.parentElement;
    const dateLabel = new Intl.DateTimeFormat(undefined, {
        day: "numeric", month: "short", timeZone: "UTC",
    });
    const theme = () => {
        const tokens = getComputedStyle(container);
        const color = (token) => tokens.getPropertyValue(`--mgr-${token}`).trim();
        return { accent: color("accent"), muted: color("muted"), line: color("line") };
    };
    const colors = theme();
    container.hidden = false;
    const chart = new window.Chart(canvas, {
        type: "line",
        data: {
            labels: series.map((day) => dateLabel.format(new Date(day.date))),
            datasets: [{
                label: "Eggs collected",
                data: series.map((day) => day.total),
                borderColor: colors.accent,
                backgroundColor: colors.accent,
                borderWidth: 2,
                pointRadius: 3,
                spanGaps: false,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            plugins: { legend: { display: false } },
            scales: {
                x: { ticks: { color: colors.muted, maxTicksLimit: 7, maxRotation: 0 }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { color: colors.muted, precision: 0 }, grid: { color: colors.line } },
            },
        },
    });

    new MutationObserver(() => {
        const next = theme();
        const dataset = chart.data.datasets[0];
        dataset.borderColor = dataset.backgroundColor = next.accent;
        chart.options.scales.x.ticks.color = chart.options.scales.y.ticks.color = next.muted;
        chart.options.scales.y.grid.color = next.line;
        chart.update("none");
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
})();
