// Plays a short example question on the home page, word by word.
document.addEventListener('DOMContentLoaded', () => {
  const text = document.getElementById('demo-text');
  const buzz = document.getElementById('demo-buzz');
  const result = document.getElementById('demo-result');
  if (!text || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  const words = text.textContent.trim().split(' ');
  const BUZZ_AT = 4; // buzz just after "...means"
  let timer;

  function run() {
    let i = 0;
    text.textContent = '';
    const caret = document.createElement('span');
    caret.className = 'caret';
    result.textContent = '';
    buzz.classList.remove('pressed');
    text.appendChild(caret);
    timer = setInterval(() => {
      caret.before(words[i] + ' ');
      i++;
      if (i === BUZZ_AT) {
        clearInterval(timer);
        buzz.classList.add('pressed');
        setTimeout(() => {
          result.textContent = 'Certamen. Correct, +11 points';
          caret.remove();
          text.append(words.slice(i).join(' '));
          setTimeout(run, 3500);
        }, 900);
      }
    }, 343);
  }
  run();
});
