fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = 1.0_f64;
    for _ in 0..n {
        x += 1.0 / x;
    }
    println!("{}", (x * 1000000.0) as i64);
}
