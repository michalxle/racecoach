import QtQuick

// Druga aplikacja prowadzi jazdę na tej samej bazie: wolno stroić siły, reszta czeka do końca.
Banner {
    visible: backend.baseRide !== ""
    kind: "info"
    title: "Trwa jazda: " + backend.baseRide
    text: "Możesz zmieniać ustawienia Force Feedback, a moc tylko do limitu stanowiska. Po jeździe wrócą wartości sprzed niej. "
        + "Zapis w bazie, kalibracja, test, restart i ustawienia silnika są zablokowane do końca jazdy."
}
