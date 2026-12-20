document.addEventListener('click',e=>{const b=e.target.closest('[data-copy]');if(b){navigator.clipboard.writeText(document.getElementById(b.dataset.copy).innerText);b.textContent='✓';}});
