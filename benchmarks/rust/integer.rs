fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = 17_i64;
    for _ in 0..n {
        let y = x * 48271;
        x = y - (y / 2147483647) * 2147483647;
    }
    println!("{}", x);
}
