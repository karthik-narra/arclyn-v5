try {
  const saved = localStorage.getItem('arclyn.theme')
  if (['Midnight', 'Daylight', 'Emerald', 'Sand'].includes(saved))
    document.documentElement.dataset.theme = saved
} catch {}
