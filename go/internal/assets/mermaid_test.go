package assets

import (
	"bytes"
	"testing"
)

func TestPinnedOfflineMermaid(t *testing.T) {
	b, err := Mermaid()
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(b, []byte("mermaid")) {
		t.Fatal("Mermaid API absent")
	}
	license, err := FS.ReadFile("MERMAID-LICENSE")
	if err != nil || !bytes.Contains(license, []byte("MIT License")) {
		t.Fatal("MIT license absent")
	}
	if _, err = FS.ReadFile("hummingbird-sentoku.png"); err != nil {
		t.Fatal(err)
	}
}
