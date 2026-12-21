/* Trip source-file assets panel. */

(function () {
    'use strict';

    var _link = null;

    function _formatBytes(bytes) {
        if (!bytes) return '';
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    }

    function _iconForMime(mime, kind) {
        if (kind === 'link') return 'fa-link';
        if (!mime) return 'fa-file';
        if (mime.startsWith('image/')) return 'fa-image';
        if (mime === 'application/pdf') return 'fa-file-pdf';
        if (mime.includes('spreadsheet') || mime.includes('excel')) return 'fa-file-excel';
        if (mime.includes('word') || mime.includes('document')) return 'fa-file-word';
        if (mime === 'application/json') return 'fa-file-code';
        return 'fa-file-alt';
    }

    function _removeCard(card) {
        card.style.opacity = '0';
        setTimeout(function () {
            card.remove();
            _updateCount();
        }, 200);
    }

    function _updateCount() {
        var list = document.getElementById('assets-list');
        var countEl = document.getElementById('assets-count');
        if (!list || !countEl) return;
        var n = list.querySelectorAll('.asset-card').length;
        countEl.textContent = n > 0 ? '(' + n + ')' : '';
    }

    function _buildCard(asset) {
        var card = document.createElement('div');
        card.className = 'asset-card';
        card.dataset.id = asset.id;

        if (asset.is_image) {
            var img = document.createElement('img');
            img.src = '/api/trips/' + encodeURIComponent(_link) + '/assets/' + asset.id + '/file';
            img.className = 'asset-thumb';
            img.alt = asset.original_name;
            card.appendChild(img);
        } else {
            var icon = document.createElement('i');
            icon.className = 'fas ' + _iconForMime(asset.mime_type, asset.kind) + ' asset-icon';
            card.appendChild(icon);
        }

        var info = document.createElement('div');
        info.className = 'asset-info';

        var name = document.createElement(asset.kind === 'link' ? 'a' : 'span');
        name.className = 'asset-name';
        name.textContent = asset.original_name;
        if (asset.kind === 'link') {
            name.href = asset.url;
            name.target = '_blank';
            name.rel = 'noopener noreferrer';
        }
        info.appendChild(name);

        if (asset.file_size) {
            var size = document.createElement('span');
            size.className = 'asset-size';
            size.textContent = _formatBytes(asset.file_size);
            info.appendChild(size);
        }

        card.appendChild(info);

        var del = document.createElement('button');
        del.className = 'asset-delete';
        del.title = 'Remove document';
        del.setAttribute('aria-label', 'Remove ' + asset.original_name);
        del.innerHTML = '<i class="fas fa-times"></i>';
        del.addEventListener('click', function () {
            fetch('/api/trips/' + encodeURIComponent(_link) + '/assets/' + asset.id, {method: 'DELETE'})
                .then(function (r) {
                    if (r.ok) _removeCard(card);
                })
                .catch(function (err) { console.error('delete asset', err); });
        });
        card.appendChild(del);

        return card;
    }

    function _renderAssets(assets) {
        var list = document.getElementById('assets-list');
        if (!list) return;
        list.innerHTML = '';
        assets.forEach(function (a) { list.appendChild(_buildCard(a)); });
        _updateCount();
    }

    function _el(id) { return document.getElementById(id); }

    function _showMessage(text, isError) {
        var msg = _el('assets-message');
        if (!msg) return;
        msg.textContent = text || '';
        msg.className = 'assets-message' + (text && isError ? ' assets-message-error' : '');
    }

    function _errorText(res, data) {
        if (data && data.error) return data.error;
        if (res.status === 413) return 'That file is too large.';
        return 'Something went wrong. Please try again.';
    }

    function _load() {
        return fetch('/api/trips/' + encodeURIComponent(_link) + '/assets')
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                if (data && data.assets) _renderAssets(data.assets);
            })
            .catch(function (err) { console.error('load assets', err); });
    }

    function _post(options) {
        return fetch('/api/trips/' + encodeURIComponent(_link) + '/assets', options)
            .then(function (r) {
                return r.json().catch(function () { return null; })
                    .then(function (d) { return { res: r, data: d }; });
            })
            .then(function (out) {
                if (!out.res.ok) { _showMessage(_errorText(out.res, out.data), true); return false; }
                _showMessage('');
                return _load().then(function () { return true; });
            })
            .catch(function () { _showMessage('Something went wrong. Please try again.', true); return false; });
    }

    function _submitLink(event) {
        event.preventDefault();
        var url = _el('assets-link-url').value.trim();
        if (!url) return;
        var body = JSON.stringify({ url: url, title: _el('assets-link-title').value.trim() });
        _post({ method: 'POST', headers: {'Content-Type': 'application/json'}, body: body })
            .then(function (ok) { if (ok) _el('assets-link-form').reset(); });
    }

    function _uploadFile(file) {
        var form = new FormData();
        form.append('file', file);
        _showMessage('Uploading ' + file.name + '...');
        _post({ method: 'POST', body: form });
    }

    function _bindControls() {
        var linkForm = _el('assets-link-form');
        if (!linkForm || linkForm.dataset.bound) return;
        linkForm.dataset.bound = '1';
        linkForm.addEventListener('submit', _submitLink);
        _el('assets-upload-btn').addEventListener('click', function () {
            _el('assets-file-input').click();
        });
        _el('assets-file-input').addEventListener('change', function (e) {
            var file = e.target.files[0];
            e.target.value = '';
            if (file) _uploadFile(file);
        });
    }

    function initAssets(link) {
        _link = link;
        var addArea = _el('assets-add');
        if (addArea) addArea.hidden = false;
        _bindControls();
        _load();
    }

    window.initAssets = initAssets;
})();
