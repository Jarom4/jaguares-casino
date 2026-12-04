// SIMULACIÓN independiente (no es un cálculo exacto) de la ventaja de la casa del Blackjack de VOGEL CASINO jugando la
// ESTRATEGIA BÁSICA publicada para: 6 barajas, crupier se planta en todo 17, comprueba Blackjack, paga 3:2, doblar con
// dos cartas cualesquiera (también tras dividir), dividir hasta 4 manos, ases divididos con una sola carta y sin volver a
// dividir, sin rendición ni seguro. Cada ronda usa una baraja completa de 312 cartas recién barajada, como el casino.
// Implementada aparte de la aplicación (otro lenguaje; el generador es PCG, solo para simular).
//
// Uso:  go run main.go -rounds 4000000000
package main

import (
	"flag"
	"fmt"
	"math"
	"math/rand/v2"
	"runtime"
	"sync"
)

type shoe struct {
	cards [312]uint8 // valor de Blackjack: 1 = As, 10 = diez y figuras
	next  int
	rng   *rand.PCG
}

func newShoe(seed uint64, stream uint64) *shoe {
	s := &shoe{rng: rand.NewPCG(seed, stream)}
	i := 0
	for d := 0; d < 24; d++ { // 24 palos de 13 cartas
		for r := 1; r <= 13; r++ {
			v := r
			if v > 10 {
				v = 10
			}
			s.cards[i] = uint8(v)
			i++
		}
	}
	return s
}

// entero uniforme en [0, n) sin sesgo (Lemire)
func (s *shoe) below(n uint32) uint32 {
	for {
		v := uint32(s.rng.Uint64() >> 32)
		m := uint64(v) * uint64(n)
		if uint32(m) >= n || uint32(m) >= (-n)%n {
			return uint32(m >> 32)
		}
	}
}

// Fisher–Yates perezoso: cada carta repartida es uniforme entre las que quedan de las 312
func (s *shoe) draw() int {
	j := s.next + int(s.below(uint32(312-s.next)))
	s.cards[s.next], s.cards[j] = s.cards[j], s.cards[s.next]
	v := int(s.cards[s.next])
	s.next++
	return v
}

type hand struct {
	hard, n   int
	ace       bool
	first     int
	second    int
	bet       int
	fromSplit bool
	done      bool
}

func (h *hand) add(c int) {
	if h.n == 0 {
		h.first = c
	} else if h.n == 1 {
		h.second = c
	}
	h.n++
	h.hard += c
	if c == 1 {
		h.ace = true
	}
}

func (h *hand) total() (int, bool) {
	if h.ace && h.hard <= 11 {
		return h.hard + 10, true
	}
	return h.hard, false
}

// carta visible del crupier: 2..10, y 11 para el As
func between(v, lo, hi int) bool { return v >= lo && v <= hi }

func splitPair(c, up int) bool {
	switch c {
	case 1, 8:
		return true
	case 2, 3, 7:
		return between(up, 2, 7)
	case 4:
		return between(up, 5, 6)
	case 6:
		return between(up, 2, 6)
	case 9:
		return between(up, 2, 6) || between(up, 8, 9)
	}
	return false // 5 y 10 no se dividen
}

// 'H' pedir, 'S' plantarse, 'D' doblar (si no se puede: pedir), 'd' doblar (si no se puede: plantarse)
func decide(total int, soft bool, up int) byte {
	if soft {
		switch {
		case total >= 19:
			return 'S'
		case total == 18:
			if between(up, 3, 6) {
				return 'd'
			}
			if up == 2 || up == 7 || up == 8 {
				return 'S'
			}
			return 'H'
		case total == 17:
			if between(up, 3, 6) {
				return 'D'
			}
		case total == 15 || total == 16:
			if between(up, 4, 6) {
				return 'D'
			}
		case total == 13 || total == 14:
			if between(up, 5, 6) {
				return 'D'
			}
		}
		return 'H'
	}
	switch {
	case total >= 17:
		return 'S'
	case total >= 13:
		if between(up, 2, 6) {
			return 'S'
		}
	case total == 12:
		if between(up, 4, 6) {
			return 'S'
		}
	case total == 11:
		if up <= 10 {
			return 'D'
		}
	case total == 10:
		if up <= 9 {
			return 'D'
		}
	case total == 9:
		if between(up, 3, 6) {
			return 'D'
		}
	}
	return 'H'
}

// ganancia neta en MEDIAS unidades de la apuesta inicial (el Blackjack natural vale +3)
func play(s *shoe) (net int, wagered int) {
	s.next = 0
	var hands [4]hand
	var dealer hand
	hands[0].add(s.draw())
	up := s.draw()
	dealer.add(up)
	hands[0].add(s.draw())
	dealer.add(s.draw())
	hands[0].bet = 1
	pt, _ := hands[0].total()
	dt, _ := dealer.total()
	natural, dealerNatural := pt == 21, dt == 21
	if natural || dealerNatural {
		switch {
		case natural && dealerNatural:
			return 0, 1
		case natural:
			return 3, 1
		}
		return -2, 1
	}
	upValue := up
	if up == 1 {
		upValue = 11
	}
	count := 1
	for i := 0; i < count; i++ {
		h := &hands[i]
		if h.n == 1 { // mano nacida de dividir: recibe su segunda carta
			h.add(s.draw())
		}
		for !h.done {
			if h.n == 2 && h.first == h.second && count < 4 && !(h.fromSplit && h.first == 1) && splitPair(h.first, upValue) {
				c := h.first
				bet := h.bet
				*h = hand{bet: bet, fromSplit: true}
				h.add(c)
				// la nueva mano queda inmediatamente a la derecha
				copy(hands[i+2:count+1], hands[i+1:count])
				hands[i+1] = hand{bet: bet, fromSplit: true}
				hands[i+1].add(c)
				count++
				h.add(s.draw())
				if c == 1 {
					// ases divididos: una carta cada uno y se plantan
					h.done = true
					hands[i+1].add(s.draw())
					hands[i+1].done = true
				}
				continue
			}
			t, soft := h.total()
			if t >= 21 {
				break
			}
			d := decide(t, soft, upValue)
			if (d == 'D' || d == 'd') && h.n == 2 {
				h.bet = 2
				h.add(s.draw())
				break
			}
			if d == 'S' || d == 'd' {
				break
			}
			h.add(s.draw())
		}
	}
	alive := false
	for i := 0; i < count; i++ {
		if t, _ := hands[i].total(); t <= 21 {
			alive = true
		}
	}
	if alive {
		for {
			if t, _ := dealer.total(); t >= 17 {
				break
			}
			dealer.add(s.draw())
		}
	}
	dt, _ = dealer.total()
	for i := 0; i < count; i++ {
		h := &hands[i]
		wagered += h.bet
		t, _ := h.total()
		switch {
		case t > 21:
			net -= 2 * h.bet
		case dt > 21 || t > dt:
			net += 2 * h.bet
		case t < dt:
			net -= 2 * h.bet
		}
	}
	return net, wagered
}

func main() {
	rounds := flag.Int64("rounds", 4_000_000_000, "rondas a simular")
	seed := flag.Uint64("seed", 20261130, "semilla de la simulación")
	flag.Parse()
	// número FIJO de bloques: el resultado no depende de cuántos núcleos tenga el equipo
	const blocks = 64
	type part struct {
		n                     int64
		sum, squares, wagered float64
	}
	parts := make([]part, blocks)
	var wg sync.WaitGroup
	limit := make(chan struct{}, runtime.NumCPU())
	for b := 0; b < blocks; b++ {
		wg.Add(1)
		limit <- struct{}{}
		go func(b int) {
			defer wg.Done()
			defer func() { <-limit }()
			s := newShoe(*seed, uint64(b)+1)
			var sum, squares, wagered int64
			n := *rounds / blocks
			for i := int64(0); i < n; i++ {
				v, w := play(s)
				sum += int64(v)
				squares += int64(v * v)
				wagered += int64(w)
			}
			parts[b] = part{n, float64(sum) / 2, float64(squares) / 4, float64(wagered)}
		}(b)
	}
	wg.Wait()
	var t part
	for _, p := range parts {
		t.n += p.n
		t.sum += p.sum
		t.squares += p.squares
		t.wagered += p.wagered
	}
	mean := t.sum / float64(t.n)
	sd := math.Sqrt(t.squares/float64(t.n) - mean*mean)
	half := 1.959964 * sd / math.Sqrt(float64(t.n))
	fmt.Printf("SIMULACIÓN con estrategia básica · %d rondas · semilla %d\n", t.n, *seed)
	fmt.Printf("ventaja de la casa sobre la apuesta inicial: %.4f %%  (IC 95 %%: %.4f a %.4f)\n", -mean*100, (-mean-half)*100, (-mean+half)*100)
	fmt.Printf("desviación típica por ronda: %.4f apuestas\n", sd)
	fmt.Printf("apuesta media por ronda: %.5f · retorno sobre lo apostado: %.4f %%\n", t.wagered/float64(t.n), (1+t.sum/t.wagered)*100)
}
