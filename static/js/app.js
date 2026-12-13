// app.js — JavaScript native (tanpa framework)
document.addEventListener("DOMContentLoaded", () => {

  // 1. menu mobile
  const burger = document.getElementById("burger"), menu = document.getElementById("menu");
  if (burger && menu) burger.addEventListener("click", () => menu.classList.toggle("open"));

  // 2. konfirmasi aksi penting: <form data-confirm="Yakin?">
  document.querySelectorAll("form[data-confirm]").forEach(f =>
    f.addEventListener("submit", e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

  // 3. LCH: tampilkan kolom tingkat/temuan saat NG dipilih
  document.querySelectorAll(".lch-item").forEach(item => {
    const radios = item.querySelectorAll("input[type=radio]");
    const temuan = item.querySelector("textarea");
    const sync = () => {
      const ng = item.querySelector("input[value=NG]:checked");
      item.classList.toggle("is-ng", !!ng);
      if (temuan) temuan.required = !!ng;
    };
    radios.forEach(r => r.addEventListener("change", sync));
    sync();
  });
  const allOk = document.getElementById("allOk");
  if (allOk) allOk.addEventListener("click", () => {
    document.querySelectorAll(".lch-item input[value=OK]").forEach(r => { r.checked = true; r.dispatchEvent(new Event("change")); });
  });

  // 4. Stock opname: hitung selisih & nilai selisih secara langsung
  const rp = n => "Rp " + Math.abs(n).toLocaleString("id-ID");
  document.querySelectorAll("tr[data-opname]").forEach(tr => {
    const sistem = +tr.dataset.sistem, harga = +tr.dataset.harga;
    const input = tr.querySelector("input.fisik"), selEl = tr.querySelector(".selisih"),
          nilEl = tr.querySelector(".nilai"), alasan = tr.querySelector("input.alasan");
    const hitung = () => {
      if (input.value === "") { selEl.textContent = "-"; nilEl.textContent = "-"; alasan.disabled = true; alasan.required = false; tr.className = ""; return; }
      const sel = (+input.value) - sistem;
      selEl.textContent = (sel > 0 ? "+" : "") + sel;
      nilEl.textContent = (sel < 0 ? "-" : sel > 0 ? "+" : "") + rp(sel * harga);
      alasan.disabled = sel === 0; alasan.required = sel !== 0;
      tr.className = sel === 0 ? "" : (sel < 0 ? "row-danger" : "row-warn");
    };
    input.addEventListener("input", hitung);
    hitung();
  });

  // 5. Restock/ambil part: info stok tersedia dari <option data-stok>
  document.querySelectorAll("select[data-stokinfo]").forEach(sel => {
    const info = document.getElementById(sel.dataset.stokinfo), qty = sel.form.querySelector("input[name=qty]");
    const upd = () => {
      const o = sel.selectedOptions[0];
      if (!o || !o.dataset.stok) { info.textContent = ""; return; }
      info.textContent = `Stok tersedia: ${o.dataset.stok} ${o.dataset.satuan}`;
      if (qty && sel.dataset.max === "1") qty.max = Math.max(+o.dataset.stok, 0);
    };
    sel.addEventListener("change", upd); upd();
  });

  // 6. pratinjau foto sebelum diunggah
  document.querySelectorAll("input[type=file][data-preview]").forEach(inp => {
    const img = document.getElementById(inp.dataset.preview);
    inp.addEventListener("change", () => {
      const f = inp.files[0];
      if (f && img) { img.src = URL.createObjectURL(f); img.style.display = "block"; }
    });
  });

  // 7. jam realtime WIB di topbar
  const clock = document.getElementById("clock");
  if (clock) {
    const tick = () => {
      clock.textContent = new Date().toLocaleTimeString("id-ID", { timeZone: "Asia/Jakarta", hour12: false });
    };
    tick(); setInterval(tick, 1000);
  }

  // 8. flash hilang otomatis (kecuali error)
  setTimeout(() => document.querySelectorAll(".flash.ok").forEach(f => f.remove()), 6000);
});
