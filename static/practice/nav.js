/* Division tabs: add, rename, delete. */
document.addEventListener('DOMContentLoaded', () => {
  const { api } = window.PR;
  const go = async (body) => {
    try { const r = await api('/practice/api/divisions', body); window.location.href = r.url; }
    catch (e) { window.alert(e.message); }
  };
  document.getElementById('division-add')?.addEventListener('click', () => {
    const name = window.prompt('Name of the new division (e.g. Intermediate):');
    if (name && name.trim()) go({ action: 'add', name });
  });
  const ren = document.getElementById('division-rename');
  ren?.addEventListener('click', () => {
    const name = window.prompt('Rename this division:', ren.dataset.name);
    if (name && name.trim() && name !== ren.dataset.name) go({ action: 'rename', id: Number(ren.dataset.id), name });
  });
  const del = document.getElementById('division-delete');
  del?.addEventListener('click', () => {
    if (window.confirm(`Delete the ${del.dataset.name} division? Only an empty division can be deleted.`)) go({ action: 'delete', id: Number(del.dataset.id) });
  });
});
