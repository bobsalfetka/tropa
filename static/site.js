const menu = document.querySelector('.nav-toggle');
if (menu) {
    const navigation = document.getElementById('navigation');
    menu.addEventListener('click', () => {
        const open = menu.getAttribute('aria-expanded') === 'false';
        menu.setAttribute('aria-expanded', String(open));
        navigation.dataset.open = String(open);
    });
}

const wizard = document.querySelector('[data-wizard]');
if (wizard) {
    const steps = [...wizard.querySelectorAll('fieldset')];
    const next = wizard.querySelector('[data-next]');
    const back = wizard.querySelector('[data-back]');
    const result = wizard.querySelector('[data-result]');
    let step = wizard.querySelector(':invalid')?.closest('fieldset');
    let index = Math.max(0, steps.indexOf(step));
    if (document.getElementById('recommendations')) index = steps.length - 1;

    function display(focus) {
        steps.forEach((element, position) => { element.hidden = position !== index; });
        back.hidden = index === 0;
        next.hidden = index === steps.length - 1;
        result.hidden = !next.hidden;
        wizard.querySelector('.step-count').textContent = 'Шаг ' + (index + 1) + ' из ' + steps.length;
        if (focus) steps[index].querySelector('input,select').focus();
    }

    next.addEventListener('click', () => {
        const invalid = steps[index].querySelector(':invalid');
        if (invalid) {
            invalid.reportValidity();
            return;
        }
        index++;
        display(true);
    });
    back.addEventListener('click', () => { index--; display(true); });
    wizard.addEventListener('submit', event => {
        if (index < steps.length - 1) {
            event.preventDefault();
            next.click();
        }
    });
    display(false);
}

const kit = document.querySelector('[data-kit]');
if (kit) {
    const items = [...kit.querySelectorAll('[data-item]')];
    const submit = kit.querySelector('[data-submit]');
    const blocked = submit?.disabled;
    const currency = new Intl.NumberFormat('ru-RU');
    const kilograms = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 3 });

    kit.addEventListener('input', () => {
        let total = 0;
        let weight = 0;
        let changed = false;
        for (const item of items) {
            const field = item.querySelector('input[name=qty]');
            const quantity = field.validity.valid ? Number(field.value) : Number(field.defaultValue);
            total += quantity * Number(item.dataset.price);
            weight += quantity * Number(item.dataset.grams);
            changed ||= field.value !== field.defaultValue;
        }
        kit.querySelector('[data-weight]').textContent = kilograms.format(weight / 1000) + ' кг';
        kit.querySelector('[data-total]').textContent = currency.format(total) + ' ₽';
        kit.querySelector('[data-unsaved]').hidden = !changed;
        if (submit) submit.disabled = blocked || changed;
    });
}

