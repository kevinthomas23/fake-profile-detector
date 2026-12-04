(function () {
  var saved = null
  try { saved = localStorage.getItem('theme') } catch (e) {}
  if (saved) document.documentElement.setAttribute('data-theme', saved)
  document.addEventListener('DOMContentLoaded', function () {
    var btn = document.getElementById('themeToggle')
    if (!btn) return
    function isDark() {
      var t = document.documentElement.getAttribute('data-theme')
      return t ? t === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches
    }
    function paint() { btn.textContent = isDark() ? '\u2600' : '\u263E' }
    paint()
    btn.addEventListener('click', function () {
      var next = isDark() ? 'light' : 'dark'
      document.documentElement.setAttribute('data-theme', next)
      try { localStorage.setItem('theme', next) } catch (e) {}
      paint()
    })
  })
})()
