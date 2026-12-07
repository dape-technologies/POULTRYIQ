const loginPassword = document.getElementById('password');
const passwordToggle = document.getElementById('login-password-toggle');

passwordToggle.hidden = false;
passwordToggle.addEventListener('click', () => {
    const revealPassword = loginPassword.type === 'password';
    loginPassword.type = revealPassword ? 'text' : 'password';
    passwordToggle.textContent = revealPassword ? 'Hide' : 'Show';
    passwordToggle.setAttribute('aria-label', revealPassword ? 'Hide password' : 'Show password');
});
