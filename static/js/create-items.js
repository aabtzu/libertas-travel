/**
 * Item CRUD operations for the trip editor.
 * Extracted from create.js, depends on globals: currentTrip, renderDays, renderIdeas, triggerAutoSave, etc.
 */

function showDayPickerDialog(item, triggerButton) {
    const isNotes = currentTrip.trip_type === 'notes';

    // If no days/sections exist, prompt to create one first
    if (currentTrip.days.length === 0) {
        LibertasModal.alert(isNotes
            ? 'Please add at least one section to your trip first.'
            : 'Please add at least one day to your trip first.');
        return;
    }

    // Create popup menu for day/section selection
    const existing = document.querySelector('.day-picker-popup');
    if (existing) existing.remove();

    const popup = document.createElement('div');
    popup.className = 'day-picker-popup';

    const header = document.createElement('div');
    header.className = 'day-picker-header';
    header.textContent = isNotes ? 'Add to which section?' : 'Add to which day?';
    popup.appendChild(header);

    const dayList = document.createElement('div');
    dayList.className = 'day-picker-list';

    currentTrip.days.forEach((day, index) => {
        const dayOption = document.createElement('button');
        dayOption.className = 'day-picker-option';
        if (isNotes) {
            const sectionName = day.title || `Section ${day.day_number}`;
            dayOption.innerHTML = `<strong>${escapeHtml(sectionName)}</strong>`;
        } else {
            const dateStr = day.date ? formatDate(day.date) : 'Date TBD';
            dayOption.innerHTML = `<strong>Day ${day.day_number}</strong><span>${dateStr}</span>`;
        }
        dayOption.addEventListener('click', () => {
            addItemToDay(item, index);
            popup.remove();
            triggerButton.innerHTML = '<i class="fas fa-check"></i> Added!';
            triggerButton.disabled = true;
            triggerButton.classList.add('added');
        });
        dayList.appendChild(dayOption);
    });

    popup.appendChild(dayList);

    // Position popup near button
    document.body.appendChild(popup);
    const btnRect = triggerButton.getBoundingClientRect();
    popup.style.position = 'fixed';
    popup.style.top = `${btnRect.bottom + 5}px`;
    popup.style.left = `${btnRect.left}px`;

    // Ensure popup is within viewport
    const popupRect = popup.getBoundingClientRect();
    if (popupRect.right > window.innerWidth) {
        popup.style.left = `${window.innerWidth - popupRect.width - 10}px`;
    }
    if (popupRect.bottom > window.innerHeight) {
        popup.style.top = `${btnRect.top - popupRect.height - 5}px`;
    }

    // Close on click outside
    const closeHandler = (e) => {
        if (!popup.contains(e.target) && e.target !== triggerButton) {
            popup.remove();
            document.removeEventListener('click', closeHandler);
        }
    };
    setTimeout(() => document.addEventListener('click', closeHandler), 10);
}

/**
 * Add item to a specific day
 */

function addItemToDay(item, dayIndex) {
    if (dayIndex < 0 || dayIndex >= currentTrip.days.length) return false;

    // Check for duplicates
    const newTitle = (item.title || '').toLowerCase().trim();
    if (newTitle) {
        const isDuplicate = currentTrip.days.some(day =>
            (day.items || []).some(existing => (existing.title || '').toLowerCase().trim() === newTitle)
        );
        if (isDuplicate) {
            console.log('Duplicate item not added:', item.title);
            return false;
        }
    }

    if (!currentTrip.days[dayIndex].items) {
        currentTrip.days[dayIndex].items = [];
    }

    currentTrip.days[dayIndex].items.push({
        title: item.title,
        category: item.category || 'activity',
        location: item.location || null,
        website: item.website || null,
        notes: item.notes || null,
        time: item.time || null,
        end_time: item.end_time || null
    });

    renderDays();
    triggerAutoSave();
    return true;
}

/**
 * Show add item modal
 */

function showAddItemModal(targetDayIndex) {
    document.getElementById('add-item-modal').classList.remove('hidden');
    document.getElementById('item-target-day').value = targetDayIndex !== null ? targetDayIndex : 'ideas';

    // Clear form
    document.getElementById('add-item-form').reset();
}

/**
 * Hide add item modal
 */

function hideAddItemModal() {
    document.getElementById('add-item-modal').classList.add('hidden');
}

/**
 * Handle add item form submission
 */

function handleAddItem(e) {
    e.preventDefault();

    const titleVal = document.getElementById('item-title').value.trim();
    if (!titleVal) {
        document.getElementById('item-title').focus();
        return;
    }

    const item = {
        title: titleVal,
        category: document.getElementById('item-category').value,
        start_date: document.getElementById('item-start-date').value || null,
        time: document.getElementById('item-time').value || null,
        end_time: document.getElementById('item-end-time').value || null,
        end_date: document.getElementById('item-end-date').value || null,
        location: document.getElementById('item-location').value.trim() || null,
        website: document.getElementById('item-website').value.trim() || null,
        notes: document.getElementById('item-notes').value.trim() || null,
        is_home_location: document.getElementById('item-exclude-map').checked
    };

    const targetDay = document.getElementById('item-target-day').value;

    if (targetDay === 'ideas') {
        currentTrip.ideas.push(item);
        renderIdeas();
    } else {
        const dayIndex = parseInt(targetDay);
        if (!currentTrip.days[dayIndex].items) {
            currentTrip.days[dayIndex].items = [];
        }
        currentTrip.days[dayIndex].items.push(item);
        sortDayItemsByTime(dayIndex);
        renderDays();
    }

    hideAddItemModal();
    triggerAutoSave();
}

/**
 * Delete an item from a day
 */

function deleteItem(dayIndex, itemIndex) {
    currentTrip.days[dayIndex].items.splice(itemIndex, 1);
    renderDays();
    triggerAutoSave();
}

/**
 * Edit an item in a day
 */

function editItem(dayIndex, itemIndex) {
    const item = currentTrip.days[dayIndex].items[itemIndex];
    if (!item) return;

    // Update modal title
    document.querySelector('#add-item-modal h3').textContent = 'Edit Item';

    // Show modal
    document.getElementById('add-item-modal').classList.remove('hidden');

    // Change submit behavior to update instead of add
    const form = document.getElementById('add-item-form');
    const newForm = form.cloneNode(true);
    form.parentNode.replaceChild(newForm, form);

    // Populate form values AFTER cloning (cloneNode doesn't preserve programmatic select values)
    document.getElementById('item-title').value = item.title || '';
    document.getElementById('item-category').value = normalizeCategory(item.category);
    document.getElementById('item-start-date').value = item.start_date || '';
    document.getElementById('item-time').value = item.time || '';
    document.getElementById('item-end-time').value = item.end_time || '';
    document.getElementById('item-end-date').value = item.end_date || '';
    document.getElementById('item-location').value = item.location || '';
    document.getElementById('item-website').value = item.website || '';
    document.getElementById('item-maps-link').value = item.google_maps_link || '';
    document.getElementById('item-notes').value = item.notes || '';
    document.getElementById('item-exclude-map').checked = item.is_home_location || false;
    document.getElementById('item-target-day').value = dayIndex;

    newForm.addEventListener('submit', (e) => {
        e.preventDefault();

        // Update item, preserve coordinates from original
        currentTrip.days[dayIndex].items[itemIndex] = {
            title: document.getElementById('item-title').value.trim(),
            category: document.getElementById('item-category').value,
            start_date: document.getElementById('item-start-date').value || null,
            time: document.getElementById('item-time').value || null,
            end_time: document.getElementById('item-end-time').value || null,
            end_date: document.getElementById('item-end-date').value || null,
            location: document.getElementById('item-location').value.trim() || null,
            website: document.getElementById('item-website').value.trim() || null,
            google_maps_link: document.getElementById('item-maps-link').value.trim() || null,
            notes: document.getElementById('item-notes').value.trim() || null,
            is_home_location: document.getElementById('item-exclude-map').checked,
            latitude: item.latitude || null,
            longitude: item.longitude || null,
        };

        // If the item's end_date falls outside the trip, extend the trip to cover it
        const savedEndDate = document.getElementById('item-end-date').value;
        if (savedEndDate && currentTrip.start_date && currentTrip.end_date) {
            if (savedEndDate > currentTrip.end_date) _extendTripDatesForItem(savedEndDate);
            if (savedEndDate < currentTrip.start_date) _extendTripDatesForItem(savedEndDate);
        }

        hideAddItemModal();
        sortDayItemsByTime(dayIndex);
        renderDays();
        triggerAutoSave();

        // Restore normal add behavior
        restoreAddItemForm();
    });

    // Update cancel button
    document.getElementById('cancel-item-btn')?.addEventListener('click', () => {
        hideAddItemModal();
        restoreAddItemForm();
    });
}

/**
 * Restore normal add item form behavior
 */

function restoreAddItemForm() {
    // Reset modal title
    document.querySelector('#add-item-modal h3').textContent = 'Add Item';

    const form = document.getElementById('add-item-form');
    const newForm = form.cloneNode(true);
    form.parentNode.replaceChild(newForm, form);
    newForm.addEventListener('submit', handleAddItem);
    document.getElementById('cancel-item-btn')?.addEventListener('click', hideAddItemModal);
}

/**
 * Edit an idea in the ideas pile
 */

function editIdea(ideaIndex) {
    const item = currentTrip.ideas[ideaIndex];
    if (!item) return;

    // Update modal title
    document.querySelector('#add-item-modal h3').textContent = 'Edit Idea';

    // Show modal
    document.getElementById('add-item-modal').classList.remove('hidden');

    // Change submit behavior to update instead of add
    const form = document.getElementById('add-item-form');
    const newForm = form.cloneNode(true);
    form.parentNode.replaceChild(newForm, form);

    // Populate form values AFTER cloning (cloneNode doesn't preserve programmatic select values)
    document.getElementById('item-title').value = item.title || '';
    document.getElementById('item-category').value = normalizeCategory(item.category);
    document.getElementById('item-start-date').value = item.start_date || '';
    document.getElementById('item-time').value = item.time || '';
    document.getElementById('item-end-time').value = item.end_time || '';
    document.getElementById('item-end-date').value = item.end_date || '';
    document.getElementById('item-location').value = item.location || '';
    document.getElementById('item-website').value = item.website || '';
    document.getElementById('item-maps-link').value = item.google_maps_link || '';
    document.getElementById('item-notes').value = item.notes || '';
    document.getElementById('item-exclude-map').checked = item.is_home_location || false;
    document.getElementById('item-target-day').value = 'ideas';

    newForm.addEventListener('submit', (e) => {
        e.preventDefault();

        // Update idea, preserve coordinates from original item
        currentTrip.ideas[ideaIndex] = {
            title: document.getElementById('item-title').value.trim(),
            category: document.getElementById('item-category').value,
            start_date: document.getElementById('item-start-date').value || null,
            time: document.getElementById('item-time').value || null,
            end_time: document.getElementById('item-end-time').value || null,
            end_date: document.getElementById('item-end-date').value || null,
            location: document.getElementById('item-location').value.trim() || null,
            website: document.getElementById('item-website').value.trim() || null,
            google_maps_link: document.getElementById('item-maps-link').value.trim() || null,
            notes: document.getElementById('item-notes').value.trim() || null,
            is_home_location: document.getElementById('item-exclude-map').checked,
            latitude: item.latitude || null,
            longitude: item.longitude || null,
        };

        hideAddItemModal();
        renderIdeas();
        triggerAutoSave();

        // Restore normal add behavior
        restoreAddItemForm();
    });

    // Update cancel button
    document.getElementById('cancel-item-btn')?.addEventListener('click', () => {
        hideAddItemModal();
        restoreAddItemForm();
    });
}

/**
 * Delete an idea
 */

function deleteIdea(index) {
    currentTrip.ideas.splice(index, 1);
    renderIdeas();
    triggerAutoSave();
}

/**
 * Move an idea to a specific day (called from the "Add to Day" picker)
 */
function moveIdeaToDay(ideaIndex, dayIndex) {
    const idea = currentTrip.ideas[ideaIndex];
    if (!idea) return;

    if (!currentTrip.days[dayIndex].items) {
        currentTrip.days[dayIndex].items = [];
    }
    currentTrip.days[dayIndex].items.push({
        title: idea.title,
        category: idea.category || 'activity',
        start_date: idea.start_date || null,
        time: idea.time || null,
        end_time: idea.end_time || null,
        end_date: idea.end_date || null,
        location: idea.location || null,
        website: idea.website || null,
        google_maps_link: idea.google_maps_link || null,
        notes: idea.notes || null,
        is_home_location: idea.is_home_location || false,
        latitude: idea.latitude || null,
        longitude: idea.longitude || null,
    });

    currentTrip.ideas.splice(ideaIndex, 1);
    sortDayItemsByTime(dayIndex);
    renderIdeas();
    renderDays();
    triggerAutoSave();

    // Close any open day picker
    document.querySelectorAll('.idea-day-picker').forEach(el => el.remove());
}

/**
 * Toggle the "Add to Day" picker for an idea card
 */
function toggleIdeaDayPicker(btn, ideaIndex) {
    // Close any existing picker
    document.querySelectorAll('.idea-day-picker').forEach(el => el.remove());

    if (btn.classList.contains('picker-open')) {
        btn.classList.remove('picker-open');
        return;
    }
    btn.classList.add('picker-open');

    const picker = document.createElement('div');
    picker.className = 'idea-day-picker';

    if (currentTrip.days.length === 0) {
        picker.innerHTML = '<div class="idea-day-picker-empty">No days yet</div>';
    } else {
        currentTrip.days.forEach((day, i) => {
            const label = day.date
                ? `Day ${day.day_number}: ${new Date(day.date + 'T00:00:00').toLocaleDateString('en-US', {month:'short', day:'numeric'})}`
                : `Day ${day.day_number}${day.title ? ': ' + day.title : ''}`;
            const opt = document.createElement('button');
            opt.className = 'idea-day-picker-opt';
            opt.textContent = label;
            opt.onclick = (e) => {
                e.stopPropagation();
                btn.classList.remove('picker-open');
                moveIdeaToDay(ideaIndex, i);
            };
            picker.appendChild(opt);
        });
    }

    btn.closest('.item-card').appendChild(picker);

    // Close picker when clicking outside
    setTimeout(() => {
        document.addEventListener('click', function closePicker(e) {
            if (!picker.contains(e.target) && e.target !== btn) {
                picker.remove();
                btn.classList.remove('picker-open');
                document.removeEventListener('click', closePicker);
            }
        });
    }, 0);
}

/**
 * Add item to ideas pile (used by chat)
 * Returns true if added, false if duplicate
 */

function addToIdeas(item) {
    // Check for duplicates before adding
    const newTitle = (item.title || '').toLowerCase().trim();
    if (newTitle) {
        // Check against ideas
        const isDuplicateInIdeas = currentTrip.ideas.some(
            existing => (existing.title || '').toLowerCase().trim() === newTitle
        );
        if (isDuplicateInIdeas) {
            console.log('Duplicate item not added (already in ideas):', item.title);
            return false;
        }
        // Check against day items
        const isDuplicateInDays = currentTrip.days.some(day =>
            (day.items || []).some(
                existing => (existing.title || '').toLowerCase().trim() === newTitle
            )
        );
        if (isDuplicateInDays) {
            console.log('Duplicate item not added (already in a day):', item.title);
            return false;
        }
    }

    currentTrip.ideas.push(item);
    renderIdeas();
    triggerAutoSave();
    return true;
}

// ==================== Plan Upload ====================

/**
 * Handle file upload for plans/reservations
 */

