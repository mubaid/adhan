function playPrayer(prayer) {
    if (!confirm('Play ' + prayer + ' now?')) return;
    fetch('/api/play', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({prayer: prayer})
    }).then(function(r) {
        return r.json().then(function(d) { return {ok: r.ok, data: d}; });
    }).then(function(res) {
        showToast(res.data.message || (res.ok ? 'Playing' : 'Failed'), res.ok ? 'success' : 'error');
    }).catch(function() {
        showToast('Request failed', 'error');
    });
}

function stopPlayback() {
    fetch('/api/stop', {method: 'POST'})
        .then(function(r) { return r.json(); })
        .then(function(d) { showToast(d.message || 'Stopped', 'success'); })
        .catch(function() { showToast('Request failed', 'error'); });
}
