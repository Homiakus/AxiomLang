fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = 17_i64;
    let mut sum = 0_i64;
    for _ in 0..n {
        x = x.wrapping_mul(31).wrapping_add(7);
        if x > 0 { sum += 1; } else { sum -= 1; }
    }
    println!("{}", sum);
}
