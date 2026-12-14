(function() {
    var card = document.getElementById('countdown-card');
    if (card) {
        var remaining = parseInt(card.dataset.seconds, 10) || 0;
        var display = document.getElementById('countdown');
        var tick = function() {
            if (remaining <= 0) {
                location.reload();
                return;
            }
            var h = Math.floor(remaining / 3600);
            var m = Math.floor((remaining % 3600) / 60);
            var s = remaining % 60;
            display.textContent = (h < 10 ? '0' : '') + h + ':' +
                (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
            remaining--;
        };
        tick();
        setInterval(tick, 1000);
    }

    function updateOnline() {
        var banner = document.getElementById('offline-banner');
        if (banner) banner.style.display = navigator.onLine ? 'none' : 'block';
    }
    window.addEventListener('online', updateOnline);
    window.addEventListener('offline', updateOnline);
    updateOnline();

    setInterval(function() {
        if (navigator.onLine) fetch('/api/times').catch(function() {});
    }, 60000);
})();
