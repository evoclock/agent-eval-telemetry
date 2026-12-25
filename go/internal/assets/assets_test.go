package assets

import (
	"bytes"
	"testing"
)

func TestPinnedScriptAndPalette(t *testing.T) {
	b, err := Script()
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(b, []byte("buildPlotFromRawSpecs")) {
		t.Fatal("missing raw-spec renderer")
	}
	p, err := Palette()
	if err != nil {
		t.Fatal(err)
	}
	if len(p.Order) != 11 || p.Order[0] != "Mauve" || p.Order[10] != "Olive" || p.Light50["Mauve"] != "#baa8b2" || p.Light["panel"] != "#fffdfa" {
		t.Fatal("palette schema/order mismatch")
	}
}
func TestPaletteTamperingRejected(t *testing.T) {
	b := append([]byte{}, paletteJSON...)
	b[0] = ' '
	if _, err := decodePalette(b); err == nil {
		t.Fatal("tampered palette accepted")
	}
}
