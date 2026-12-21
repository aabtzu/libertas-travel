/* Trip documents tab: list, add links, upload files, delete. */

(function () {
    'use strict';

    var link = window.location.pathname.split('/').pop();
    var base = '/api/trips/' + encodeURIComponent(link) + '/assets';
    var canEdit = false;

    function el(id) { return document.getElementById(id); }

    function formatBytes(bytes) {
        if (!bytes) return '';
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    }

    function iconFor(doc) {
        if (doc.kind === 'link') return 'fa-link';
        var mime = doc.mime_type || '';
        if (mime === 'application/pdf') return 'fa-file-pdf';
        if (mime.indexOf('image/') === 0) return 'fa-file-image';
        if (mime.indexOf('spreadsheet') !== -1 || mime.indexOf('excel') !== -1) return 'fa-file-excel';
        if (mime.indexOf('word') !== -1) return 'fa-file-word';
        return 'fa-file-alt';
    }

    function showMessage(text, isError) {
        var msg = el('docs-message');
        msg.textContent = text || '';
        msg.className = 'docs-message' + (text && isError ? ' docs-message-error' : '');
    }

    function errorText(res, data) {
        if (data && data.error) return data.error;
        if (res.status === 413) return 'That file is too large.';
        return 'Something went wrong. Please try again.';
    }

    function buildCard(doc) {
        var card = document.createElement('div');
        card.className = 'docs-card';

        var thumb;
        if (doc.is_image) {
            thumb = document.createElement('img');
            thumb.className = 'docs-thumb';
            thumb.src = base + '/' + doc.id + '/file';
            thumb.alt = '';
        } else {
            thumb = document.createElement('i');
            thumb.className = 'fas ' + iconFor(doc) + ' docs-icon';
        }
        card.appendChild(thumb);

        var info = document.createElement('div');
        info.className = 'docs-info';

        var name = document.createElement('a');
        name.className = 'docs-name';
        name.textContent = doc.original_name;
        name.target = '_blank';
        name.rel = 'noopener noreferrer';
        name.href = doc.kind === 'link' ? doc.url : base + '/' + doc.id + '/file';
        info.appendChild(name);

        var meta = document.createElement('span');
        meta.className = 'docs-meta';
        if (doc.kind === 'link') {
            try { meta.textContent = new URL(doc.url).hostname; } catch (e) { meta.textContent = ''; }
        } else {
            meta.textContent = formatBytes(doc.file_size);
        }
        info.appendChild(meta);
        card.appendChild(info);

        if (canEdit) {
            var del = document.createElement('button');
            del.type = 'button';
            del.className = 'docs-delete';
            del.setAttribute('aria-label', 'Delete ' + doc.original_name);
            del.innerHTML = '<i class="fas fa-trash"></i>';
            del.addEventListener('click', function () { deleteDoc(doc); });
            card.appendChild(del);
        }
        return card;
    }

    function render(data) {
        var docs = data.assets || [];
        var list = el('docs-list');
        list.innerHTML = '';
        docs.forEach(function (d) { list.appendChild(buildCard(d)); });
        el('docs-empty').hidden = docs.length > 0;
        el('docs-count').textContent = docs.length ? '(' + docs.length + ')' : '';
        el('docs-usage').textContent = canEdit
            ? formatBytes(data.used_bytes) + ' of ' + formatBytes(data.max_trip_bytes) + ' used'
            : '';
    }

    function load() {
        return fetch(base)
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                if (!data) return;
                canEdit = !!data.can_edit;
                el('docs-add').hidden = !canEdit;
                render(data);
            })
            .catch(function () { showMessage('Could not load documents.', true); });
    }

    function deleteDoc(doc) {
        LibertasModal.confirm('Delete "' + doc.original_name + '"?', {
            danger: true,
            confirmText: 'Delete'
        }).then(function (ok) {
            if (!ok) return;
            fetch(base + '/' + doc.id, { method: 'DELETE' })
                .then(function (r) {
                    if (!r.ok) throw new Error('delete failed');
                    showMessage('');
                    return load();
                })
                .catch(function () { showMessage('Could not delete that document.', true); });
        });
    }

    function submitLink(event) {
        event.preventDefault();
        var url = el('docs-link-url').value.trim();
        if (!url) return;
        var body = JSON.stringify({ url: url, title: el('docs-link-title').value.trim() });
        fetch(base, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body })
            .then(function (r) { return r.json().then(function (d) { return { res: r, data: d }; }); })
            .then(function (out) {
                if (!out.res.ok) { showMessage(errorText(out.res, out.data), true); return; }
                el('docs-link-form').reset();
                showMessage('');
                return load();
            })
            .catch(function () { showMessage('Something went wrong. Please try again.', true); });
    }

    function uploadFile(file) {
        var form = new FormData();
        form.append('file', file);
        showMessage('Uploading ' + file.name + '...');
        fetch(base, { method: 'POST', body: form })
            .then(function (r) {
                return r.json().catch(function () { return null; })
                    .then(function (d) { return { res: r, data: d }; });
            })
            .then(function (out) {
                if (!out.res.ok) { showMessage(errorText(out.res, out.data), true); return; }
                showMessage('');
                return load();
            })
            .catch(function () { showMessage('Upload failed. Please try again.', true); });
    }

    function init() {
        if (!el('docs-container')) return;
        el('docs-link-form').addEventListener('submit', submitLink);
        el('docs-upload-btn').addEventListener('click', function () { el('docs-file-input').click(); });
        el('docs-file-input').addEventListener('change', function (e) {
            var file = e.target.files[0];
            e.target.value = '';
            if (file) uploadFile(file);
        });
        load();
    }

    document.addEventListener('DOMContentLoaded', init);
})();
