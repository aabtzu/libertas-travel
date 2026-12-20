/* Trip Page JavaScript - Libertas */
/* This file can be edited directly - no need to regenerate HTML */

// Export trip - show format selection popup
function exportTrip() {
    showExportPopup();
}

// Show export format selection popup
function showExportPopup() {
    // Remove any existing popup
    hideExportPopup();

    var tripLink = window.location.pathname.split('/').pop();

    // Create overlay
    var overlay = document.createElement('div');
    overlay.className = 'export-popup-overlay';
    overlay.id = 'export-popup-overlay';
    overlay.onclick = hideExportPopup;
    document.body.appendChild(overlay);

    // Create popup
    var popup = document.createElement('div');
    popup.className = 'export-popup';
    popup.id = 'export-popup';
    popup.innerHTML =
        '<button class="popup-close" onclick="hideExportPopup()">&times;</button>' +
        '<h3><i class="fas fa-download"></i> Export Trip</h3>' +
        '<p class="export-popup-subtitle">Choose export format:</p>' +
        '<div class="export-options">' +
            '<button class="export-option" onclick="downloadExport(\'json\')">' +
                '<i class="fas fa-file-code"></i>' +
                '<span class="export-option-title">JSON Data</span>' +
                '<span class="export-option-desc">Full trip data for backup or import</span>' +
            '</button>' +
            '<button class="export-option" onclick="downloadExport(\'ics\')">' +
                '<i class="fas fa-calendar-alt"></i>' +
                '<span class="export-option-title">Calendar (ICS)</span>' +
                '<span class="export-option-desc">Import into Google Calendar, Apple Calendar, Outlook</span>' +
            '</button>' +
        '</div>';

    document.body.appendChild(popup);
}

// Hide export popup
function hideExportPopup() {
    var overlay = document.getElementById('export-popup-overlay');
    var popup = document.getElementById('export-popup');
    if (overlay) overlay.remove();
    if (popup) popup.remove();
}

// Download export in specified format
function downloadExport(format) {
    var tripLink = window.location.pathname.split('/').pop();
    hideExportPopup();

    if (format === 'ics') {
        window.location.href = '/api/trips/' + encodeURIComponent(tripLink) + '/calendar.ics';
    } else {
        window.location.href = '/api/trips/' + encodeURIComponent(tripLink) + '/export';
    }
}

// Shared helper, copy a trip to the current user's account then open editor.
// Used by both editTrip() (non-owner path) and copyTripToMyTrips().
function _copyTripAndEdit(tripLink) {
    fetch('/api/copy-trip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ link: tripLink })
    })
    .then(function(r) { return r.json(); })
    .then(function(copyData) {
        if (copyData.success && copyData.new_link) {
            window.location.href = '/create.html?edit=' + encodeURIComponent(copyData.new_link);
        } else {
            LibertasModal.alert('Failed to copy trip: ' + (copyData.error || 'Unknown error'));
        }
    })
    .catch(function(err) {
        LibertasModal.alert('Failed to copy trip: ' + err);
    });
}

// Edit trip - navigate to create page with trip loaded.
// If user doesn't own the trip, copy it first.
function editTrip() {
    var tripLink = window.location.pathname.split('/').pop();

    fetch('/api/trip/' + encodeURIComponent(tripLink) + '/can-edit')
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.canEdit) {
                window.location.href = '/create.html?edit=' + encodeURIComponent(tripLink);
            } else {
                LibertasModal.confirm('This is a shared trip. Would you like to copy it to your trips before editing?').then(function(confirmed) {
                    if (confirmed) _copyTripAndEdit(tripLink);
                });
            }
        })
        .catch(function() {
            // If check fails, try to edit anyway (server will reject if not owner)
            window.location.href = '/create.html?edit=' + encodeURIComponent(tripLink);
        });
}

// Copy a public trip to the current user's account (shown to logged-in non-owners).
function copyTripToMyTrips() {
    var tripLink = window.location.pathname.split('/').pop();
    LibertasModal.confirm('Copy this trip to your account?').then(function(confirmed) {
        if (confirmed) _copyTripAndEdit(tripLink);
    });
}

// Copy the current trip URL to clipboard (shown to owners).
function copyShareLink() {
    var url = window.location.href;
    function showConfirm() {
        LibertasModal.alert('Link copied!\n' + url);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(showConfirm).catch(function() {
            _fallbackCopyToClipboard(url);
            showConfirm();
        });
    } else {
        _fallbackCopyToClipboard(url);
        showConfirm();
    }
}

function _fallbackCopyToClipboard(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;opacity:0;top:0;left:0;';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
}

// Regenerate map with fresh geocoding
function regenerateMap() {
    var tripLink = window.location.pathname.split('/').pop();

    // Show loading state
    var mapLoading = document.getElementById('map-loading');
    if (mapLoading) {
        mapLoading.classList.remove('hidden');
        mapLoading.innerHTML = '<div class="map-loading-spinner"></div>' +
            '<div class="map-loading-text">Regenerating map...</div>' +
            '<div class="map-loading-subtext">This may take a minute</div>';
    }

    fetch('/api/retry-geocoding', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ link: tripLink })
    })
    .then(function(r) { return r.json(); })
    .then(function(data) {
        if (data.success) {
            // Start fast polling - page will auto-refresh when complete
            var badge = document.getElementById('map-status-badge');
            if (badge) badge.innerHTML = '<i class="fas fa-spinner fa-spin" style="color:#667eea;margin-left:5px;"></i>';
            if (typeof mapPolling !== 'undefined') {
                mapPolling.startFastPolling();
            }
        } else {
            LibertasModal.alert('Failed to regenerate map: ' + (data.error || 'Unknown error'));
            if (mapLoading) mapLoading.classList.add('hidden');
        }
    })
    .catch(function(err) {
        LibertasModal.alert('Failed to regenerate map: ' + err);
        if (mapLoading) mapLoading.classList.add('hidden');
    });
}

// Tab switching
function switchTab(tabName) {
    // Remove active class from all tabs and content
    document.querySelectorAll('.tab').forEach(function(t) { t.classList.remove('active'); });
    document.querySelectorAll('.tab-content').forEach(function(c) { c.classList.remove('active'); });

    // Add active class to selected tab and content
    document.querySelector('.tab[onclick*="' + tabName + '"]').classList.add('active');
    document.getElementById(tabName + '-tab').classList.add('active');
}

// Initialize Leaflet Map
var map = null;
var markers = [];

function initMap() {
    var mapLoading = document.getElementById('map-loading');
    var mapContainer = document.getElementById('leaflet-map');

    if (!mapData || mapData.error) {
        if (mapLoading) {
            mapLoading.innerHTML = '<div class="map-status-error"><i class="fas fa-exclamation-triangle"></i></div>' +
                '<div class="map-loading-text map-status-error">Map not available</div>' +
                '<div class="map-loading-subtext">' + (mapData.error || 'No location data') + '</div>';
        }
        return;
    }

    // Create Leaflet map
    map = L.map('leaflet-map').setView([mapData.center.lat, mapData.center.lng], mapData.zoom);

    // Add tile layer from shared config
    LibertasMap.addTileLayer(map);

    // Category icon mapping
    // Add markers with category icons
    mapData.markers.forEach(function(markerData, index) {
        var iconClass = CATEGORY_ICONS[markerData.category] || 'fa-map-marker-alt';

        // Create custom div icon for Leaflet
        var icon = L.divIcon({
            className: 'custom-marker',
            html: '<div style="width: 28px; height: 28px; border-radius: 50%; display: flex; align-items: center; justify-content: center; border: 2px solid white; box-shadow: 0 2px 4px rgba(0,0,0,0.3); background-color: ' + markerData.color + ';"><i class="fas ' + iconClass + '" style="color: white; font-size: 12px;"></i></div>',
            iconSize: [28, 28],
            iconAnchor: [14, 14],
            popupAnchor: [0, -14]
        });

        var marker = L.marker([markerData.position.lat, markerData.position.lng], { icon: icon })
            .addTo(map)
            .bindPopup(markerData.info, { maxWidth: 350 });

        markers.push(marker);
    });

    // Hide loading overlay
    if (mapLoading) mapLoading.classList.add('hidden');

    // Fix Leaflet size calculation for hidden containers
    setTimeout(function() {
        map.invalidateSize();
    }, 100);
}

// Initialize map when map tab becomes visible
(function() {
    var mapInitialized = false;

    function tryInitMap() {
        if (mapInitialized) return;
        if (mapData && mapData.markers && mapData.markers.length > 0 && !mapData.error) {
            mapInitialized = true;
            initMap();
        } else if (mapData && mapData.error) {
            // Show error message
            var mapLoading = document.getElementById('map-loading');
            if (mapLoading) {
                mapLoading.innerHTML = '<div class="map-status-error"><i class="fas fa-exclamation-triangle"></i></div>' +
                    '<div class="map-loading-text map-status-error">Map not available</div>' +
                    '<div class="map-loading-subtext">' + mapData.error + '</div>';
            }
        }
    }

    // Override switchTab to init map when map tab is selected
    var _originalSwitchTab = switchTab;
    switchTab = function(tabName) {
        _originalSwitchTab(tabName);
        if (tabName === 'map') {
            setTimeout(tryInitMap, 50);
        }
    };

    // Also check on page load if map tab is active
    document.addEventListener('DOMContentLoaded', function() {
        var mapTabContent = document.getElementById('map-tab');
        if (mapTabContent && mapTabContent.classList.contains('active')) {
            setTimeout(tryInitMap, 100);
        }
    });
})();

// Item popup - using event delegation for calendar items (click) and column items (double-click)
// Uses shared item-detail.js for popup display

document.addEventListener('click', function(event) {
    // Handle "+N more" click in calendar
    var moreElement = event.target.closest('.calendar-item-more');
    if (moreElement && moreElement.hasAttribute('data-hidden-items')) {
        event.stopPropagation();
        showCalendarMorePopup(moreElement);
        return;
    }

    // Handle calendar item click
    var calendarItem = event.target.closest('.calendar-item');
    if (calendarItem && calendarItem.hasAttribute('data-title')) {
        event.stopPropagation();
        showItemDetailPopup(calendarItem, event);
    }
});

// Double-click on column items, night-stay, or activity items to show detail popup
document.addEventListener('dblclick', function(event) {
    // Grid view items
    var columnItem = event.target.closest('.column-item');
    if (columnItem && columnItem.hasAttribute('data-title')) {
        event.stopPropagation();
        showItemDetailPopup(columnItem, event);
        return;
    }
    // Grid view night stay
    var nightStay = event.target.closest('.night-stay');
    if (nightStay && nightStay.hasAttribute('data-title')) {
        event.stopPropagation();
        showItemDetailPopup(nightStay, event);
        return;
    }
    // List view items
    var activityItem = event.target.closest('.activity');
    if (activityItem && activityItem.hasAttribute('data-title')) {
        event.stopPropagation();
        showItemDetailPopup(activityItem, event);
    }
});

// Store hidden items data for click handling
var _hiddenItemsData = [];

function showCalendarMorePopup(element) {
    // Remove any existing popup
    hideItemDetailPopup();

    // Parse hidden items data
    try {
        _hiddenItemsData = JSON.parse(element.getAttribute('data-hidden-items'));
    } catch (e) {
        console.error('Failed to parse hidden items:', e);
        return;
    }

    // Create overlay
    var overlay = document.createElement('div');
    overlay.className = 'item-detail-overlay';
    overlay.onclick = hideItemDetailPopup;
    document.body.appendChild(overlay);

    // Create popup
    var popup = document.createElement('div');
    popup.className = 'item-detail-popup calendar-more-popup';
    popup.id = 'item-detail-popup';

    var itemsHtml = '<div class="more-items-list">';
    _hiddenItemsData.forEach(function(item, index) {
        var iconClass = CATEGORY_ICONS[item.category] || 'fa-calendar-day';
        var detailParts = [];
        if (item.time) detailParts.push(item.time);
        if (item.location) detailParts.push(item.location);
        var detail = detailParts.join(' • ');

        // Make items clickable to show detail
        itemsHtml += '<div class="more-item" data-hidden-index="' + index + '" style="cursor:pointer;">' +
            '<div class="more-item-icon ' + item.category + '"><i class="fas ' + iconClass + '"></i></div>' +
            '<div class="more-item-content">' +
                '<div class="more-item-title">' + escapeHtml(item.title) + '</div>' +
                (detail ? '<div class="more-item-detail">' + escapeHtml(detail) + '</div>' : '') +
                (item.website ? '<div class="more-item-link"><i class="fas fa-globe"></i></div>' : '') +
            '</div>' +
        '</div>';
    });
    itemsHtml += '</div>';

    popup.innerHTML =
        '<button class="popup-close" onclick="hideItemDetailPopup()">&times;</button>' +
        '<div class="popup-header">' +
            '<div class="popup-title">More Activities</div>' +
        '</div>' +
        itemsHtml;

    document.body.appendChild(popup);

    // Add click handlers for items in the list
    popup.querySelectorAll('.more-item[data-hidden-index]').forEach(function(itemEl) {
        itemEl.addEventListener('click', function(e) {
            var idx = parseInt(itemEl.getAttribute('data-hidden-index'));
            var itemData = _hiddenItemsData[idx];
            if (itemData) {
                showItemDetailFromData(itemData, itemEl);
            }
        });
    });

    // Position popup near the clicked element (account for scroll)
    var rect = element.getBoundingClientRect();
    var popupRect = popup.getBoundingClientRect();
    var scrollX = window.pageXOffset || document.documentElement.scrollLeft;
    var scrollY = window.pageYOffset || document.documentElement.scrollTop;

    var left = rect.left + scrollX + rect.width / 2 - popupRect.width / 2;
    var top = rect.bottom + scrollY + 8;

    // Keep within viewport
    if (left < scrollX + 10) left = scrollX + 10;
    if (left + popupRect.width > scrollX + window.innerWidth - 10) {
        left = scrollX + window.innerWidth - popupRect.width - 10;
    }
    if (top + popupRect.height > scrollY + window.innerHeight - 10) {
        top = rect.top + scrollY - popupRect.height - 8;
    }

    popup.style.left = left + 'px';
    popup.style.top = top + 'px';
}

// escapeHtml(), defined in main.js

// Legacy function name for compatibility
function hideCalendarItemPopup() {
    hideItemDetailPopup();
}

// Map status polling - only poll if map is pending/processing
var mapPolling = (function() {
    var tripLink = window.location.pathname.split('/').pop();
    var mapLoading = document.getElementById('map-loading');
    var mapBadge = document.getElementById('map-status-badge');
    var pollInterval = null;
    var wasNotReady = false;

    function checkMapStatus() {
        fetch('/api/map-status?link=' + encodeURIComponent(tripLink))
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (data.map_status === 'ready') {
                    if (mapBadge) mapBadge.innerHTML = '';
                    if (pollInterval) clearInterval(pollInterval);
                    // Reload if we were waiting, OR if the page was rendered without map data
                    // (mapData.pending=true means the DB had no map_data when page was served).
                    // Guard against infinite reload: if status=ready but map_data is still
                    // missing after a reload, the trip is in a stuck state ("ready" written
                    // without map_data ever being computed). Show an error instead of looping.
                    var needsReload = wasNotReady || (mapData && mapData.pending);
                    if (needsReload) {
                        var reloadFlag = 'libertas_reload_' + tripLink;
                        if (sessionStorage.getItem(reloadFlag) === '1') {
                            // We already reloaded once and the page came back still pending
                            // server's map_data is stuck. Stop the loop and show an error.
                            sessionStorage.removeItem(reloadFlag);
                            if (mapLoading) {
                                mapLoading.innerHTML =
                                    '<div class="map-status-error"><i class="fas fa-exclamation-triangle"></i></div>' +
                                    '<div class="map-loading-text map-status-error">Map data is stuck</div>' +
                                    '<div class="map-loading-subtext">' +
                                    'The trip is marked ready but has no map data. ' +
                                    'Use the "Regen Map" button in the header, or contact support.' +
                                    '</div>';
                            }
                            if (mapBadge) {
                                mapBadge.innerHTML =
                                    '<i class="fas fa-exclamation-circle" style="color:#e74c3c;margin-left:5px;"></i>';
                            }
                        } else {
                            sessionStorage.setItem(reloadFlag, '1');
                            window.location.reload();
                        }
                    } else {
                        // Successful reload, clear the guard so future visits start fresh
                        sessionStorage.removeItem('libertas_reload_' + tripLink);
                        if (mapLoading) {
                            // Status is ready and page already has map data, just hide spinner
                            mapLoading.classList.add('hidden');
                        }
                    }
                } else if (data.map_status === 'error') {
                    if (mapLoading) {
                        mapLoading.innerHTML = '<div class="map-status-error"><i class="fas fa-exclamation-triangle"></i></div>' +
                            '<div class="map-loading-text map-status-error">Map generation failed</div>' +
                            '<div class="map-loading-subtext">' + (data.map_error || 'Unknown error') + '</div>';
                    }
                    if (mapBadge) mapBadge.innerHTML = '<i class="fas fa-exclamation-circle" style="color:#e74c3c;margin-left:5px;"></i>';
                    if (pollInterval) clearInterval(pollInterval);
                } else if (data.map_status === 'pending' || data.map_status === 'processing') {
                    wasNotReady = true;
                    if (mapLoading) mapLoading.classList.remove('hidden');
                    if (mapBadge) mapBadge.innerHTML = '<i class="fas fa-spinner fa-spin" style="color:#667eea;margin-left:5px;"></i>';
                }
            })
            .catch(function(err) {
                console.log('Map status check failed:', err);
            });
    }

    // Start polling with faster interval for regen
    function startFastPolling() {
        wasNotReady = true;
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(checkMapStatus, 2000); // Poll every 2 seconds during regen
        checkMapStatus(); // Check immediately
    }

    checkMapStatus();
    pollInterval = setInterval(checkMapStatus, 5000);

    // Expose function to trigger fast polling after regen
    return { startFastPolling: startFastPolling };
})();

// ===================== Trip view chat =====================

var _tripChatHistory = [];
var _tripChatAbort = null;

(function initTripChat() {
    var sidebar = document.getElementById('chat-sidebar');
    var overlay = document.getElementById('sidebar-overlay');
    var fab = document.getElementById('mobile-chat-fab');
    var closeBtn = document.getElementById('sidebar-close-btn');
    var sendBtn = document.getElementById('chat-send-btn');
    var input = document.getElementById('chat-input');

    if (!sidebar) return;

    var layout = document.getElementById('trip-layout');
    var toggleBtn = document.getElementById('trip-chat-toggle');

    function openSidebar() {
        if (layout) layout.classList.remove('sidebar-hidden');
        sidebar.classList.add('open');
        if (overlay) overlay.classList.add('visible');
        if (input) input.focus();
    }

    function closeSidebar() {
        if (layout) layout.classList.add('sidebar-hidden');
        sidebar.classList.remove('open');
        if (overlay) overlay.classList.remove('visible');
    }

    function toggleSidebar() {
        if (layout && layout.classList.contains('sidebar-hidden')) {
            openSidebar();
        } else {
            closeSidebar();
        }
    }

    if (fab) fab.addEventListener('click', openSidebar);
    if (toggleBtn) toggleBtn.addEventListener('click', toggleSidebar);
    if (closeBtn) closeBtn.addEventListener('click', closeSidebar);
    if (overlay) overlay.addEventListener('click', closeSidebar);
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && sidebar.classList.contains('open')) closeSidebar();
    });

    LibertasChat.init({
        inputId: 'chat-input',
        sendBtnId: 'chat-send-btn',
        onSend: function(msg) { _tripChatSend(msg); }
    });

    document.querySelectorAll('.suggestion-chip').forEach(function(chip) {
        chip.addEventListener('click', function() {
            if (input) {
                input.value = chip.textContent;
                input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
            }
        });
    });

    // Desktop: sidebar starts open alongside content (flex layout).
    // Mobile: sidebar is a drawer, starts closed. FAB triggers openSidebar.
    if (window.innerWidth >= 1024) {
        openSidebar();
    }
})();

function _tripChatAppend(role, text) {
    var msgs = document.getElementById('chat-messages');
    if (!msgs) return;
    var msgDiv = document.createElement('div');
    msgDiv.className = 'chat-message ' + role;
    var avatar = document.createElement('div');
    avatar.className = 'avatar';
    avatar.innerHTML = role === 'assistant'
        ? '<i class="fas fa-feather-alt"></i>'
        : '<i class="fas fa-user"></i>';
    var bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.innerHTML = mdToHtml(text);
    msgDiv.appendChild(avatar);
    msgDiv.appendChild(bubble);
    msgs.appendChild(msgDiv);
    msgs.scrollTop = msgs.scrollHeight;
}

function _tripChatTyping() {
    var msgs = document.getElementById('chat-messages');
    if (!msgs) return null;
    var indicator = document.createElement('div');
    indicator.className = 'chat-message assistant';
    indicator.id = 'trip-typing-indicator';
    indicator.innerHTML = '<div class="avatar"><i class="fas fa-feather-alt"></i></div>'
        + '<div class="bubble typing-indicator"><span></span><span></span><span></span></div>';
    msgs.appendChild(indicator);
    msgs.scrollTop = msgs.scrollHeight;
    return indicator;
}

async function _tripChatSend(message) {
    var input = document.getElementById('chat-input');
    var sendBtn = document.getElementById('chat-send-btn');
    if (input) input.value = '';

    _tripChatAppend('user', message);
    _tripChatHistory.push({role: 'user', content: message});

    var typing = _tripChatTyping();
    var tripLink = window.location.pathname.replace(/^\//, '').replace(/\.html$/, '');
    if (tripLink.includes('/')) tripLink = tripLink.split('/').pop();

    try {
        var res = await fetch('/api/trips/' + tripLink + '/view-chat', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({message: message, history: _tripChatHistory.slice(-6)})
        });
        var data = await res.json();
        if (typing) typing.remove();
        var reply = data.success ? data.response : (data.error || 'Something went wrong. Please try again.');
        _tripChatAppend('assistant', reply);
        if (data.success) _tripChatHistory.push({role: 'assistant', content: data.response});
        if (data.reload) {
            // The chat made edits to the trip - reload the page to reflect them.
            setTimeout(function() { window.location.reload(); }, 1200);
        }
    } catch (e) {
        if (typing) typing.remove();
        if (e.name !== 'AbortError') _tripChatAppend('assistant', 'Network error. Please try again.');
    }
}
