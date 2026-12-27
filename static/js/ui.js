/* ui.js — ธีมสว่าง/มืด และเมนูบนจอแคบ ใช้ร่วมกันทุกหน้า รวมถึงหน้าเข้าสู่ระบบที่ไม่โหลด app.js
   โหลดใน <head> แบบไม่ defer เพื่อตั้งธีมก่อนวาดหน้า หน้าจอจึงไม่กระพริบขาวตอนเปลี่ยนหน้าในดาร์กโหมด */
(function () {
  const KEY = 'nids_theme', root = document.documentElement;
  const saved = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };

  function apply(theme) {
    root.dataset.theme = theme === 'dark' ? 'dark' : 'light';   // ค่าเริ่มต้นคือธีมสว่าง
    document.dispatchEvent(new Event('themechange'));           // app.js ใช้เปลี่ยนสีกราฟ
  }
  function label() {
    const next = root.dataset.theme === 'dark' ? 'เปลี่ยนเป็นธีมสว่าง' : 'เปลี่ยนเป็นธีมมืด';
    document.querySelectorAll('[data-theme-toggle]').forEach(b => { b.title = next; b.setAttribute('aria-label', next); });
  }
  function menu(open) {
    const app = document.getElementById('app');
    if (!app) return;
    app.classList.toggle('menu-open', open);
    document.querySelector('[data-menu-toggle]').setAttribute('aria-expanded', open);
  }

  apply(saved());
  document.addEventListener('DOMContentLoaded', label);
  document.addEventListener('themechange', label);
  window.addEventListener('storage', e => { if (e.key === KEY) apply(e.newValue); });   // แท็บอื่นเปลี่ยนตาม

  document.addEventListener('click', e => {
    if (e.target.closest('[data-theme-toggle]')) {
      const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
      try { localStorage.setItem(KEY, next); } catch (err) { /* เบราว์เซอร์ปิด storage: ใช้ได้เฉพาะหน้านี้ */ }
      apply(next);
    } else if (e.target.closest('[data-menu-toggle]')) {
      menu(!document.getElementById('app').classList.contains('menu-open'));
    } else if (e.target.closest('.scrim')) {
      menu(false);
    }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') menu(false); });
})();
