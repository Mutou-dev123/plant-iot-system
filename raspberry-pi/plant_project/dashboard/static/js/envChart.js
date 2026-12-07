// デバイスカードを切り替えながら、表示中のカードのグラフを更新する

(() => {
    const cards = [...document.querySelectorAll(".device-card")];

    // デバイスが登録されていない場合は、切り替え処理を行わない
    if (cards.length === 0) {
        return;
    }

    const deviceTabs = [...document.querySelectorAll(".device-tab")];
    const carousel = document.getElementById("device-carousel");
    const previousButton = document.getElementById("device-prev");
    const nextButton = document.getElementById("device-next");

    // 作成済みのグラフをデバイスIDごとに記憶する
    const charts = new Map();

    let activeIndex = 0;
    let countdownTimer = null;
    let secondsUntilRefresh = 0;
    let touchStartX = null;
    let wheelLocked = false;

    function updateNavigation() {
        deviceTabs.forEach((tab, index) => {
            const isActive = index === activeIndex;

            tab.classList.toggle("is-active", isActive);
            tab.setAttribute("aria-pressed", String(isActive));
        });

        if (previousButton) {
            previousButton.disabled = activeIndex === 0;
        }

        if (nextButton) {
            nextButton.disabled = activeIndex === cards.length - 1;
        }
    }

    function showCountdown(card) {
        const countdown = card.querySelector(".update-countdown");

        if (countdown) {
            countdown.textContent = `次回更新まで ${secondsUntilRefresh} 秒`;
        }
    }

    function createChart(canvas, data) {
        return new Chart(canvas.getContext("2d"), {
            type: "line",
            data: {
                labels: data.labels,
                datasets: [
                    {
                        label: "土壌水分（％）",
                        data: data.moisture,
                        yAxisID: "y",
                        borderColor: "#0dcaf0",
                        backgroundColor: "rgba(13, 202, 240, 0.1)",
                        borderWidth: 3,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        tension: 0.3,
                    },
                    {
                        label: "温度（℃）",
                        data: data.temperature,
                        yAxisID: "y1",
                        borderColor: "#dc3545",
                        backgroundColor: "rgba(220, 53, 69, 0.1)",
                        borderWidth: 3,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        tension: 0.3,
                    },
                    {
                        label: "湿度（％）",
                        data: data.humidity,
                        yAxisID: "y",
                        borderColor: "#198754",
                        backgroundColor: "rgba(25, 135, 84, 0.1)",
                        borderWidth: 3,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        tension: 0.3,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    // 凡例はテンプレート内のHTMLで表示する
                    legend: {
                        display: false,
                    },
                },
                scales: {
                    x: {
                        grid: { color: "#dddddd" },
                        ticks: { color: "#666666" },
                    },
                    y: {
                        position: "left",
                        min: 0,
                        max: 100,
                        grid: { color: "#dddddd" },
                        ticks: {
                            color: "#666666",
                            stepSize: 20,
                            callback: (value) => `${value}%`,
                        },
                    },
                    y1: {
                        position: "right",
                        min: -20,
                        max: 50,
                        grid: { drawOnChartArea: false },
                        ticks: {
                            color: "#666666",
                            stepSize: 10,
                            callback: (value) => `${value}℃`,
                        },
                    },
                },
            },
        });
    }

    async function refreshChart(index) {
        const card = cards[index];
        const deviceId = card.dataset.deviceId;
        const canvas = card.querySelector(".env-chart");

        const response = await fetch(
            `/api/chart-data/?device_id=${encodeURIComponent(deviceId)}`
        );

        if (!response.ok) {
            throw new Error(`グラフデータを取得できませんでした（${response.status}）`);
        }

        const data = await response.json();

        // 通信中に別のカードへ切り替わっていたら、非表示のカードは描画しない
        if (index !== activeIndex) {
            return;
        }

        let chart = charts.get(deviceId);

        if (!chart) {
            chart = createChart(canvas, data);
            charts.set(deviceId, chart);
            return;
        }

        chart.data.labels = data.labels;
        chart.data.datasets[0].data = data.moisture;
        chart.data.datasets[1].data = data.temperature;
        chart.data.datasets[2].data = data.humidity;

        // hidden 状態でサイズが決まらなかったグラフを、表示後に再調整する
        chart.resize();
        chart.update();
    }

    function startCountdown() {
        const card = cards[activeIndex];
        const intervalSeconds = Math.max(
            1,
            Number(card.dataset.intervalSeconds) || 300
        );

        secondsUntilRefresh = intervalSeconds;
        showCountdown(card);

        clearInterval(countdownTimer);

        countdownTimer = setInterval(async () => {
            secondsUntilRefresh -= 1;

            if (secondsUntilRefresh <= 0) {
                // 次の更新が終わってから、そのデバイスの間隔を再設定する
                try {
                    await refreshChart(activeIndex);
                } catch (error) {
                    console.error(error);
                }

                // 更新中にカードが切り替わっていたら、切り替え先のタイマーを変えない
                if (Number(card.dataset.deviceIndex) !== activeIndex) {
                    return;
                }

                secondsUntilRefresh = intervalSeconds;
            }

            showCountdown(card);
        }, 1000);
    }

    function activateCard(index) {
        // 端を越えて切り替えない
        if (index < 0 || index >= cards.length) {
            return;
        }

        activeIndex = index;

        cards.forEach((card, cardIndex) => {
            card.hidden = cardIndex !== activeIndex;
            card.classList.toggle("is-active", cardIndex === activeIndex);
        });

        updateNavigation();

        // 切り替え直後にグラフを取得し、そのデバイスの間隔でカウントダウンを開始
        refreshChart(activeIndex).catch(console.error);
        startCountdown();
    }

    deviceTabs.forEach((tab, index) => {
        tab.addEventListener("click", () => activateCard(index));
    });

    previousButton?.addEventListener("click", () => {
        activateCard(activeIndex - 1);
    });

    nextButton?.addEventListener("click", () => {
        activateCard(activeIndex + 1);
    });

    // タッチ操作では、指を横に動かしてカードを切り替える
    carousel?.addEventListener("touchstart", (event) => {
        touchStartX = event.changedTouches[0].clientX;
    }, { passive: true });

    carousel?.addEventListener("touchend", (event) => {
        if (touchStartX === null) {
            return;
        }

        const movedX = event.changedTouches[0].clientX - touchStartX;

        if (Math.abs(movedX) >= 50) {
            activateCard(activeIndex + (movedX < 0 ? 1 : -1));
        }

        touchStartX = null;
    }, { passive: true });

    // 横ホイールだけを切り替えに使う。縦ホイールはページスクロールに残す
    carousel?.addEventListener("wheel", (event) => {
        if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) {
            return;
        }

        event.preventDefault();

        // 1回のホイール操作で複数枚進むのを抑える
        if (wheelLocked) {
            return;
        }

        wheelLocked = true;
        activateCard(activeIndex + (event.deltaX > 0 ? 1 : -1));

        setTimeout(() => {
            wheelLocked = false;
        }, 250);
    }, { passive: false });

    // 左右キーでも切り替える。フォーム入力中はキー操作を奪わない
    document.addEventListener("keydown", (event) => {
        if (event.altKey || event.ctrlKey || event.metaKey) {
            return;
        }

        if (event.target.closest("input, textarea, select, [contenteditable='true']")) {
            return;
        }

        if (event.key === "ArrowLeft") {
            event.preventDefault();
            activateCard(activeIndex - 1);
        } else if (event.key === "ArrowRight") {
            event.preventDefault();
            activateCard(activeIndex + 1);
        }
    });

    // 最初のカードを表示し、そのグラフの取得と更新タイマーを開始する
    activateCard(0);
})();