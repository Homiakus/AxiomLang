fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = 13_i64;
    for i in 0..n {
        x = x.wrapping_mul(x).wrapping_add(i);
    }
    println!("{}", x);
}
