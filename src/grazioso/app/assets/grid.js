/*
 * Fills gaps in how AG Grid presents the table: names, a length limit and a scrollbar fix.
 * Programmer: Michael Soto | Date: November 26, 2026 | Version: 2.5.0
 * Intent: a screen reader user should hear which column a filter button belongs to, what the
 * checkbox column is for and what the table holds; nobody should be able to type a filter the
 * server will refuse; and the headings should always sit over their own columns.
 * Decision: AG Grid gives every filter-row button the same fixed name, leaves the checkbox
 * column's heading empty and has no length limit for filter boxes, so this script sets those
 * attributes itself. The label and the limit come from data attributes on the grid's frame in
 * layout.py, so the numbers live in one place. AG Grid draws header cells only for the columns
 * in view and draws them again after a scroll or a reload, so a MutationObserver reapplies the
 * attributes, one pass per burst of changes. When keyboard focus moves to a column out of view,
 * the headings, the rows and the scrollbar could end up at different positions, so headings sat
 * over the wrong columns; after each focus move the three are lined up again.
 * Dash loads every .js file in assets/ by itself, so the page template needs no script tag.
 */

(function () {
    "use strict";

    var queued = false;
    var TEXT_INPUTS = ".ag-root-wrapper input.ag-text-field-input, .ag-popup input.ag-text-field-input";
    var SELECTION_HEADING = '.ag-header-cell[col-id="ag-Grid-SelectionColumn"]';

    // Returns the visible heading of the column `colId` in this grid header, or "" if none.
    function columnHeading(header, colId) {
        var selector = '.ag-header-cell[col-id="' + CSS.escape(colId) + '"] .ag-header-cell-text';
        var text = header.querySelector(selector);
        return text ? text.textContent.trim() : "";
    }

    // Sets an attribute only when it differs, so unchanged elements are left alone.
    function setOnce(element, name, value) {
        if (element && element.getAttribute(name) !== value) {
            element.setAttribute(name, value);
        }
    }

    // Names every filter-row button after its column, and the checkbox column after its job.
    function nameHeaderControls() {
        document.querySelectorAll(".ag-header").forEach(function (header) {
            header.querySelectorAll(".ag-floating-filter[col-id]").forEach(function (cell) {
                var heading = columnHeading(header, cell.getAttribute("col-id"));
                if (heading) {
                    setOnce(cell.querySelector(".ag-floating-filter-button-button"), "aria-label",
                        "Filter options for " + heading);
                }
            });
            header.querySelectorAll(SELECTION_HEADING).forEach(function (cell) {
                if (!cell.classList.contains("ag-floating-filter")) {
                    setOnce(cell, "aria-label", "Select an animal");
                }
            });
        });
    }

    // Labels each grid with the heading its frame names, and caps its text filter boxes.
    function applyFrameSettings() {
        document.querySelectorAll("[data-grid-label]").forEach(function (frame) {
            var grid = frame.querySelector('[role="grid"], [role="treegrid"]');
            setOnce(grid, "aria-labelledby", frame.getAttribute("data-grid-label"));
            var limit = frame.getAttribute("data-max-text");
            if (limit) {
                // Filter menus open in popups that AG Grid may place outside the frame.
                document.querySelectorAll(TEXT_INPUTS).forEach(function (input) {
                    setOnce(input, "maxlength", limit);
                });
            }
        });
    }

    // Runs every fix once; called through queue() so bursts of changes cost one pass.
    function applyAll() {
        queued = false;
        nameHeaderControls();
        applyFrameSettings();
    }

    // Schedules one pass, however many changes arrive before it runs. A zero-delay timer is used
    // rather than requestAnimationFrame, which browsers pause while a tab is in the background.
    function queue() {
        if (!queued) {
            queued = true;
            window.setTimeout(applyAll, 0);
        }
    }

    // Lines the headings, the rows and the scrollbar up on the part that holds keyboard focus.
    // Moving focus to a cell out of view makes the browser scroll only the part holding that
    // cell, and the browser does not always report that scroll, so AG Grid cannot follow it.
    function alignColumns(root) {
        var header = root.querySelector(".ag-header-viewport");
        var rows = root.querySelector(".ag-center-cols-viewport");
        var bar = root.querySelector(".ag-body-horizontal-scroll-viewport");
        if (!header || !rows) {
            return;
        }
        var left = header.contains(document.activeElement) ? header.scrollLeft : rows.scrollLeft;
        [header, rows, bar].forEach(function (part) {
            if (part && Math.abs(part.scrollLeft - left) > 1) {
                part.scrollLeft = left;
            }
        });
    }

    // Runs alignColumns once the browser has finished moving focus inside a grid.
    function onFocusIn(event) {
        var root = event.target instanceof Element && event.target.closest(".ag-root-wrapper");
        if (root) {
            window.setTimeout(function () {
                alignColumns(root);
            }, 0);
        }
    }

    // Only added and removed elements are watched, so setting an attribute never triggers a pass.
    new MutationObserver(queue).observe(document.documentElement, { childList: true, subtree: true });
    document.addEventListener("focusin", onFocusIn);
    queue();
})();
