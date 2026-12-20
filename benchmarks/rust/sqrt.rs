fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = 0.0_f64;
    for i in 0..n {
        x = (x + i as f64).sqrt();
    }
    println!("{}", (x * 1000000.0) as i64);
}
