package assets

import (
	"bytes"
	"testing"
)

func TestPinnedCreamLogo(t *testing.T) {
	b, err := Logo()
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(b, []byte(`stroke="#f2ede3"`)) {
		t.Fatal("cream logo stroke changed")
	}
}
