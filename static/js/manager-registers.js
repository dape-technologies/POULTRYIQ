function enhanceManagerRegister(table) {
    const header = table.tHead;
    if (!header || header.rows.length !== 1 || table.tBodies.length !== 1) return;

    const headings = Array.from(header.rows[0].cells);
    const body = table.tBodies[0];
    const rows = Array.from(body.rows);
    const isEmptyRow = (row) => row.cells.length === 1 && row.cells[0].colSpan === headings.length;
    const isSimpleCell = (cell) => cell.colSpan === 1 && cell.rowSpan === 1;
    if (headings.length < 2 || !headings.every(isSimpleCell)) return;
    if (!rows.every((row) => isEmptyRow(row) ||
        (row.cells.length === headings.length && Array.from(row.cells).every(isSimpleCell)))) return;

    // Keep a single copy of each control, including payroll's bulk payment fields.
    table.setAttribute('role', 'table');
    header.setAttribute('role', 'rowgroup');
    body.setAttribute('role', 'rowgroup');
    header.rows[0].setAttribute('role', 'row');
    headings.forEach((heading) => {
        heading.setAttribute('role', 'columnheader');
        heading.scope = 'col';
        if (heading.querySelector('input')) table.classList.add('manager-register-has-toolbar');
    });

    rows.forEach((row) => {
        row.setAttribute('role', 'row');
        Array.from(row.cells).forEach((cell, index) => {
            cell.setAttribute('role', cell.tagName === 'TH' ? 'rowheader' : 'cell');
            if (isEmptyRow(row)) return;
            const column = headings[index];
            const heading = column.querySelector('input') ? cell.querySelector('input')?.getAttribute('aria-label') : column.textContent.trim();
            if (heading) {
                const label = document.createElement('span');
                label.className = 'manager-cell-label';
                label.setAttribute('aria-hidden', 'true');
                label.textContent = heading;
                cell.prepend(label);
            }
            if (cell.querySelector('form, textarea, select')) cell.classList.add('manager-cell-wide');
        });
    });
    table.classList.add('manager-stacked-register');
}

document.querySelectorAll('.manager-workflow .main-content .table-responsive > table.table')
    .forEach(enhanceManagerRegister);
